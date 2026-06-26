import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.request
import zipfile
import xml.etree.ElementTree as ET


TEXT_EXTENSIONS = {".bsl", ".json", ".md", ".mslx", ".txt", ".xml"}
DEFAULT_TIMEOUT_SECONDS = 300


def _json(payload):
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _clamp(value, minimum, maximum):
    return max(minimum, min(int(value), maximum))


def _absolute(path, name, must_exist=True):
    if not path or not os.path.isabs(path):
        raise ValueError(f"{name} must be an absolute path.")
    resolved = os.path.abspath(path)
    if must_exist and not os.path.exists(resolved):
        raise FileNotFoundError(f"{name} not found: {resolved}")
    return resolved


def _decode(raw):
    for encoding in ("utf-8-sig", "utf-8", "cp1251"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_text(file_path, zip_entry="", max_bytes=32 * 1024 * 1024):
    resolved = _absolute(file_path, "file_path")
    if resolved.lower().endswith(".zip"):
        with zipfile.ZipFile(resolved, "r") as archive:
            entries = [entry for entry in archive.infolist() if not entry.is_dir()]
            if not entries:
                raise ValueError("ZIP archive does not contain files.")
            if zip_entry:
                selected = next((entry for entry in entries if entry.filename == zip_entry), None)
                if selected is None:
                    raise ValueError(f"ZIP entry not found: {zip_entry}")
            elif len(entries) == 1:
                selected = entries[0]
            else:
                raise ValueError("zip_entry is required when ZIP contains more than one file.")
            if selected.file_size > max_bytes:
                raise ValueError(f"ZIP entry exceeds {max_bytes} bytes.")
            return _decode(archive.read(selected)), {
                "file_path": resolved,
                "zip_entry": selected.filename,
                "size_bytes": selected.file_size,
            }
    if os.path.getsize(resolved) > max_bytes:
        raise ValueError(f"Text file exceeds {max_bytes} bytes.")
    with open(resolved, "rb") as source:
        return _decode(source.read()), {
            "file_path": resolved,
            "size_bytes": os.path.getsize(resolved),
        }


def _local_name(tag):
    return tag.split("}", 1)[1] if "}" in tag else tag


def _child_elements(node, name=""):
    return [child for child in list(node) if not name or _local_name(child.tag) == name]


def _property_nodes(node):
    return {
        child.attrib.get("name", ""): next(iter(_child_elements(child, "Value")), None)
        for child in _child_elements(node, "Property")
    }


def _scalar_value(node):
    if node is None:
        return None
    nil = next((value for key, value in node.attrib.items() if _local_name(key) == "nil"), "")
    if str(nil).lower() == "true":
        return None
    text = (node.text or "").strip()
    value_type = next((value for key, value in node.attrib.items() if _local_name(key) == "type"), "")
    if value_type.endswith("boolean"):
        return text.lower() == "true"
    if value_type.endswith(("decimal", "int", "integer")):
        try:
            return int(text)
        except ValueError:
            return text
    return text


def _property_scalar_map(node):
    return {name: _scalar_value(value) for name, value in _property_nodes(node).items()}


def _array_rows(value_node):
    values = _child_elements(value_node, "Value") if value_node is not None else []
    rows = []
    for child in values:
        props = _property_nodes(child)
        if not props:
            continue
        scalars = _property_scalar_map(child)
        if scalars.get("ЭтоТаблицаЗначений") is True and "КолонкиТаблицыЗначений" in scalars:
            continue
        rows.append(child)
    return rows


def _compact_scalar_map(node, excluded=()):
    excluded = set(excluded)
    result = {}
    for name, value in _property_nodes(node).items():
        if name in excluded or _child_elements(value, "Value"):
            continue
        scalar = _scalar_value(value)
        if isinstance(scalar, str) and len(scalar) > 500:
            scalar = scalar[:500] + "... [truncated]"
        result[name] = scalar
    return result


def _mapping_row(node, direction, scope, table_name=""):
    row = _compact_scalar_map(node)
    return {
        "direction": direction,
        "scope": scope,
        "table_name": table_name,
        "enabled": row.get("Выгружать") if direction == "export" else row.get("Загружать"),
        "one_c_field": row.get("ИмяИсточника") if direction == "export" else row.get("ИмяПриемника"),
        "mobile_smarts_field": row.get("ИмяПриемника") if direction == "export" else row.get("ИмяИсточника"),
        "source_kind": row.get("ТипИсточника"),
        "target_kind": row.get("ТипПриемника"),
        "match_method": row.get("СпособСопоставления"),
        "properties": row,
    }


def _parse_serialized_array_rows(text):
    if not isinstance(text, str) or not text.lstrip().startswith("<"):
        return []
    try:
        return _array_rows(ET.fromstring(text))
    except ET.ParseError:
        return []


def _table_part_row(node, direction):
    row = _compact_scalar_map(node)
    mobile_smarts_table = row.get("ТабличнаяЧастьДокументаMS")
    settings_name = row.get("НастройкаТЧСтрокой")
    if isinstance(settings_name, str) and settings_name.lstrip().startswith("<"):
        settings_name = ""
    column_mappings = []
    for property_name in (
        "ТабличнаяЧастьДокумента1ССтрокой",
        "НастройкаТЧСтрокой",
    ):
        raw_value = _scalar_value(_property_nodes(node).get(property_name))
        nested_rows = _parse_serialized_array_rows(raw_value)
        if nested_rows:
            column_mappings.extend(
                _mapping_row(mapping, direction, "table_part", mobile_smarts_table)
                for mapping in nested_rows
            )
    return {
        "direction": direction,
        "mobile_smarts_table": mobile_smarts_table,
        "one_c_table": row.get("ТабличнаяЧастьДокумента1С") or row.get("ТабличнаяЧасть1С"),
        "settings_name": settings_name,
        "column_mappings": column_mappings,
        "properties": row,
    }


def _find_embedded_business_process_xml(root):
    for node in root.iter():
        text = (node.text or "").strip()
        if "<Structure" not in text or "НастройкиБизнесПроцессов" not in text:
            continue
        try:
            return ET.fromstring(text)
        except ET.ParseError:
            continue
    raise ValueError("Embedded НастройкиБизнесПроцессов XML was not found in customsettings.xml.")


def _find_outer_setting(root, setting_name):
    for node in root.iter():
        if node.attrib.get("name") != setting_name:
            continue
        for child in node.iter():
            if _local_name(child.tag) == "Value":
                return (child.text or "").strip()
    return ""


def _business_process_row(node):
    props = _property_nodes(node)
    scalars = _compact_scalar_map(
        node,
        excluded=(
            "НастройкаВыгрузкиПолей",
            "НастройкаВыгрузкиТЧ",
            "НастройкаЗагрузкиПолей",
            "НастройкаЗагрузкиТЧ",
        ),
    )
    header_mappings = []
    for property_name, direction in (
        ("НастройкаВыгрузкиПолей", "export"),
        ("НастройкаЗагрузкиПолей", "import"),
    ):
        header_mappings.extend(
            _mapping_row(row, direction, "header")
            for row in _array_rows(props.get(property_name))
        )
    table_parts = []
    for property_name, direction in (
        ("НастройкаВыгрузкиТЧ", "export"),
        ("НастройкаЗагрузкиТЧ", "import"),
    ):
        table_parts.extend(
            _table_part_row(row, direction)
            for row in _array_rows(props.get(property_name))
        )
    return {
        "business_process_id": scalars.get("ID_БизнесПроцесса"),
        "name": scalars.get("Название"),
        "enabled": scalars.get("Используется"),
        "is_standard": scalars.get("ЭтоТиповойБизнесПроцесс"),
        "one_c_source_document": scalars.get("ТипИсходногоДокумента1С"),
        "one_c_result_document": scalars.get("ТипРезультирующегоДокумента1С"),
        "mobile_smarts_document": scalars.get("ТипДокументаMS"),
        "header_mappings": header_mappings,
        "table_parts": table_parts,
        "properties": scalars,
    }


def _load_business_process_index(database_path):
    database = _absolute(database_path, "database_path")
    settings_path = os.path.join(database, "customsettings.xml")
    text, _ = _read_text(settings_path)
    outer_root = ET.fromstring(text)
    inner_root = _find_embedded_business_process_xml(outer_root)
    business_processes_value = _property_nodes(inner_root).get("НастройкиБизнесПроцессов")
    if business_processes_value is None:
        raise ValueError("НастройкиБизнесПроцессов array was not found.")
    processes = [_business_process_row(node) for node in _array_rows(business_processes_value)]
    return {
        "database_path": database,
        "settings_path": settings_path,
        "one_c_base_address": _find_outer_setting(outer_root, "OneCBaseAddress"),
        "business_processes": processes,
    }


def _matches_document(process, document_type_name):
    needle = (document_type_name or "").strip().casefold()
    if not needle:
        return True
    return any(
        needle == str(value or "").casefold()
        for value in (
            process.get("mobile_smarts_document"),
            process.get("one_c_source_document"),
            process.get("one_c_result_document"),
        )
    )


def _matches_process_id(process, business_process_id):
    needle = (business_process_id or "").strip().casefold()
    return not needle or needle == str(process.get("business_process_id") or "").casefold()


def _contains_variable(value, variable_name):
    needle = (variable_name or "").strip().casefold()
    return bool(needle) and needle in str(value or "").casefold()


def _mapping_matches(mapping, variable_name):
    return any(
        _contains_variable(value, variable_name)
        for value in (
            mapping.get("one_c_field"),
            mapping.get("mobile_smarts_field"),
            mapping.get("properties", {}).get("ПрЗначение"),
            mapping.get("properties", {}).get("ИсЗначение"),
        )
    )


def _resolve_v8(v8_path=""):
    explicit = (v8_path or "").strip() or os.getenv("ONEC_V8_PATH", "").strip()
    candidates = [explicit] if explicit else []
    for root in (os.getenv("ProgramFiles", r"C:\Program Files"), os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        platform_root = os.path.join(root, "1cv8")
        if os.path.isdir(platform_root):
            for version in sorted(os.listdir(platform_root), reverse=True):
                candidates.append(os.path.join(platform_root, version, "bin", "1cv8.exe"))
    for candidate in candidates:
        executable = os.path.join(candidate, "1cv8.exe") if os.path.isdir(candidate) else candidate
        if executable and os.path.isfile(executable):
            return os.path.abspath(executable)
    raise FileNotFoundError("1cv8.exe not found. Pass v8_path or set ONEC_V8_PATH.")


def _run_designer(arguments, infobase_path, v8_path="", username="", password="", timeout_seconds=DEFAULT_TIMEOUT_SECONDS):
    executable = _resolve_v8(v8_path)
    infobase = _absolute(infobase_path, "infobase_path")
    with tempfile.TemporaryDirectory(prefix="mslx_mcp_1c_") as temp_dir:
        log_file = os.path.join(temp_dir, "designer.log")
        command = [executable, "DESIGNER", "/F", infobase]
        if username:
            command.append(f"/N{username}")
        if password:
            command.append(f"/P{password}")
        command.extend(arguments)
        command.extend(["/Out", log_file, "/DisableStartupDialogs"])
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_clamp(timeout_seconds, 30, 3600),
        )
        log = ""
        if os.path.exists(log_file):
            with open(log_file, "r", encoding="utf-8-sig", errors="replace") as source:
                log = source.read().strip()
        return {
            "ok": completed.returncode == 0,
            "exit_code": completed.returncode,
            "v8_path": executable,
            "infobase_path": infobase,
            "log": log,
            "stderr": completed.stderr.strip(),
        }


def _one_c_mcp_request(endpoint_url, method="", params=None, username="", password="", timeout_seconds=60):
    endpoint = str(endpoint_url or "").strip()
    if not endpoint.lower().startswith(("http://", "https://")):
        raise ValueError("endpoint_url must start with http:// or https://.")
    username = username or os.getenv("ONEC_MCP_USERNAME", "")
    password = password or os.getenv("ONEC_MCP_PASSWORD", "")
    headers = {"Accept": "application/json"}
    if username or password:
        credentials = f"{username}:{password}".encode("utf-8")
        headers["Authorization"] = "Basic " + base64.b64encode(credentials).decode("ascii")
    data = None
    http_method = "GET"
    if method:
        http_method = "POST"
        headers["Content-Type"] = "application/json; charset=utf-8"
        data = json.dumps({
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params or {},
        }, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(endpoint, data=data, headers=headers, method=http_method)
    try:
        with urllib.request.urlopen(request, timeout=_clamp(timeout_seconds, 1, 300)) as response:
            payload = response.read().decode("utf-8-sig", errors="replace")
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8-sig", errors="replace")
        raise RuntimeError(f"1C MCP returned HTTP {exc.code}: {details[:2000]}") from exc
    return json.loads(payload)


def _one_c_mcp_call_tool(endpoint_url, tool_name, arguments, username="", password="", timeout_seconds=60):
    response = _one_c_mcp_request(
        endpoint_url,
        "tools/call",
        {"name": tool_name, "arguments": arguments},
        username,
        password,
        timeout_seconds,
    )
    if "error" in response:
        raise RuntimeError(f"1C MCP tool call failed: {response['error']}")
    return response.get("result", {})


def _one_c_mcp_text(result):
    return "\n".join(
        str(item.get("text", ""))
        for item in result.get("content", [])
        if item.get("type") == "text"
    )


def _bsl_quote(value):
    return '"' + str(value).replace('"', '""') + '"'


def _bsl_multiline_string(value):
    lines = str(value).replace("\r\n", "\n").replace("\r", "\n").split("\n")
    return " + Символы.ПС + ".join(_bsl_quote(line) for line in lines)


def _read_one_c_storage_setting(endpoint_url, setting_key, username="", password="", timeout_seconds=60):
    code = (
        "Результат = ЗначениеВСтрокуВнутр("
        "ХранилищеОбщихНастроек.Загрузить("
        f"{_bsl_quote(setting_key)}));"
    )
    result = _one_c_mcp_call_tool(
        endpoint_url,
        "testbslcode",
        {"code": code},
        username,
        password,
        timeout_seconds,
    )
    return _one_c_mcp_text(result)


def _internal_string_values(serialized):
    return re.findall(r'\{"S","([^"]*)"\}', serialized or "")


BUSINESS_PROCESS_FIELDS = {
    "ID_БизнесПроцесса",
    "Используется",
    "ЭтоТиповойБизнесПроцесс",
    "Название",
    "ТипИсходногоДокумента1С",
    "ТипРезультирующегоДокумента1С",
    "ТипДокументаMS",
    "ЗагружатьВТотЖе",
    "КоллективнаяРабота",
    "КонтрольКоличества",
    "СоздаватьНовыйДокументПриЗагрузке",
    "ПроводитьДокументПослеЗагрузки",
    "ЗаписыватьДокументПослеЗагрузки",
    "КопияДокументаДляКаждогоПользователя",
    "Доступность",
    "ВыполнитьТолькоПроизвольныйКод",
    "ВыполнитьТолькоПроизвольныйКодВыгрузка",
    "НазначитьПользователю",
    "Комментарий",
    "НастройкаВыгрузкиПолей",
    "НастройкаВыгрузкиТЧ",
    "НастройкаЗагрузкиПолей",
    "НастройкаЗагрузкиТЧ",
    "СвязиТабличныхЧастей",
    "ОбработчикВыгрузкиДокумента",
    "ОбработчикЗагрузкиДокумента",
    "Обработчик_ПередЗаполнениемДокумента",
    "Обработчик_ПослеЗаполненияДокумента",
    "Обработчик_ПослеОткрытияФормыДокумента",
    "Обработчик_ПередВыгрузкойДокумента",
    "Обработчик_ПослеВыгрузкиДокумента",
    "Обработчик_ПослеОтправкиДокумента",
    "ID_ПроизвольногоКода_Выгрузка_Документ",
    "ID_ПроизвольногоКода_Загрузка_Документ",
    "ТипОбработчикаВыгрузки",
    "ТипОбработчикаЗагрузки",
    "ВидОбработчика_ПередВыгрузкойДокумента",
    "ВидОбработчика_ПослеВыгрузкиДокумента",
    "ВидОбработчика_ПослеОтправкиДокумента",
    "ВидОбработчика_ПередЗаполнениемДокумента",
    "ВидОбработчика_ПослеЗаполненияДокумента",
    "ВидОбработчика_ПослеОткрытияФормыДокумента",
}


def _load_json_dict(raw, name):
    value = json.loads(raw or "{}")
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object string.")
    return value


def _validate_business_process_updates(updates, require_identity=False):
    unknown = sorted(set(updates) - BUSINESS_PROCESS_FIELDS)
    if unknown:
        raise ValueError(f"Unsupported business-process fields: {', '.join(unknown)}")
    process_id = str(updates.get("ID_БизнесПроцесса", "")).strip()
    if process_id and not process_id.startswith("BP"):
        raise ValueError("ID_БизнесПроцесса must start with BP.")
    if require_identity:
        if not process_id:
            raise ValueError("ID_БизнесПроцесса is required.")
        if not str(updates.get("Название", "")).strip():
            raise ValueError("Название is required.")


def _bsl_value(value, lines, counter):
    if value is None:
        return "Неопределено"
    if value is True:
        return "Истина"
    if value is False:
        return "Ложь"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value).replace(".", ",")
    if isinstance(value, str):
        return _bsl_quote(value)
    counter[0] += 1
    variable = f"ds_Value{counter[0]}"
    if isinstance(value, list):
        lines.append(f"{variable} = Новый Массив;")
        for item in value:
            lines.append(f"{variable}.Добавить({_bsl_value(item, lines, counter)});")
        return variable
    if isinstance(value, dict):
        lines.append(f"{variable} = Новый Структура;")
        for key, item in value.items():
            lines.append(f"{variable}.Вставить({_bsl_quote(key)}, {_bsl_value(item, lines, counter)});")
        return variable
    raise ValueError(f"Unsupported JSON value type: {type(value).__name__}")


def _business_process_bsl(main_processor_path, process_id, updates, layer, node_id=""):
    processor = _absolute(main_processor_path, "main_processor_path")
    if not processor.lower().endswith(".epf"):
        raise ValueError("main_processor_path must point to an EPF file.")
    if layer not in ("custom", "overrides"):
        raise ValueError("layer must be custom or overrides.")
    settings_name = (
        "НастройкиБизнесПроцессов_Пользовательские"
        if layer == "custom"
        else "НастройкиБизнесПроцессов_ПользовательскиеНастройки"
    )
    getter = (
        "ГлЯдро_ПолучитьИзКэшаСтруктуруПользовательскихНастроекБизнесПроцессов"
        if layer == "custom"
        else "ГлЯдро_ПолучитьИзКэшаСтруктуруИзмененныхТиповыхНастроекБизнесПроцессов"
    )
    lines = [
        f"ds_Processor = ВнешниеОбработки.Создать({_bsl_quote(processor)});",
        'ds_Context = Новый Структура("ИдентификаторФормы,MSToken", Новый УникальныйИдентификатор(), ds_Processor.ГлЯдро_ПолучитьВременныйMSToken1C());',
        'ds_Interface = ds_Processor.ГлЯдро_ПолучитьДанныеИзХранилища1С("Cleverence_ТипИнтерфейса");',
        'Если ds_Interface <> "REST_API" Тогда ВызватьИсключение "Поддерживается только REST_API"; КонецЕсли;',
        'ds_Connection = ds_Processor.ГлЯдро_ПолучитьДанныеИзХранилища1С("Cleverence_ПараметрыПодключенияMS");',
        'ds_Context.Вставить("ТипИнтерфейса", ПоместитьВоВременноеХранилище(ds_Interface, ds_Context.ИдентификаторФормы));',
        'ds_Context.Вставить("ПараметрыПодключенияMS", ПоместитьВоВременноеХранилище(ds_Connection, ds_Context.ИдентификаторФормы));',
        'ds_Context.Вставить("REST_API_СтруктураПодключенияБазыMS", ПоместитьВоВременноеХранилище(ds_Connection, ds_Context.ИдентификаторФормы));',
        'ds_Processor.ГлЯдро_ПолучитьДанныеДляИнициализацииИзКэша("APA_MCP", ds_Context);',
        f"ds_Layer = ds_Processor.{getter}(ds_Context);",
        'ds_BackupKey = "Cleverence_AI_Backup_НастройкиБП_" + СтрЗаменить(Строка(Новый УникальныйИдентификатор()), "-", "_");',
        'ХранилищеОбщихНастроек.Сохранить(ds_BackupKey, "", ds_Layer);',
        "ds_Processes = ds_Layer.НастройкиБизнесПроцессов;",
        'Если ТипЗнч(ds_Processes) <> Тип("Массив") Тогда',
        "    ds_Processes = Новый Массив;",
        "    ds_DefaultLayer = ds_Processor.ГлЯдро_ПолучитьИзКэшаСтруктуруНастроекПоУмолчаниюБизнесПроцессов(ds_Context);",
        '    Если ТипЗнч(ds_DefaultLayer.НастройкиБизнесПроцессов) = Тип("Массив") И ds_DefaultLayer.НастройкиБизнесПроцессов.Количество() Тогда',
        "        ds_Processes.Добавить(ds_DefaultLayer.НастройкиБизнесПроцессов[0]);",
        "    КонецЕсли;",
        "КонецЕсли;",
        f'ds_Matches = ds_Processor.ГлЯдро_НайтиВМассивеСтруктурПоОтбору(ds_Processes, Новый Структура("ID_БизнесПроцесса", {_bsl_quote(process_id)}));',
        "Если ds_Matches = Неопределено Тогда",
        "    ds_Process = Новый Структура;",
        "    ds_Processes.Добавить(ds_Process);",
        "Иначе",
        "    ds_Process = ds_Matches[0];",
        "КонецЕсли;",
    ]
    value_lines = []
    counter = [0]
    assignments = []
    for key, value in updates.items():
        expression = _bsl_value(value, value_lines, counter)
        assignments.append(f"ds_Process.Вставить({_bsl_quote(key)}, {expression});")
    lines.extend(value_lines)
    lines.extend(assignments)
    lines.extend([
        "ds_Layer = ds_Processor.ГлЯдро_СкомпоноватьСтруктуруНастроекДляСохранения(ds_Processes, ds_Processor.ГлЯдро_ПолучитьВерсиюСтруктурыНастроекОбработки(), ds_Context);",
        f'ds_Processor.ГлЯдро_СохранитьНастройкуВБазеSMARTS({_bsl_quote(settings_name)}, ds_Layer, {_bsl_quote(node_id)}, ds_Context);',
        f'ds_Processor.ГлЯдро_ЗаписатьВКэшНастройкуSMARTS({_bsl_quote(settings_name)}, ds_Layer, ds_Context);',
        "ds_Processor.ГлЯдро_СобратьОбщуюСтруктуруБизнесПроцессов(ds_Context);",
        "ds_Processor.ГлЯдро_ВыгрузитьБизнесПроцессыВБазуSMARTS(ds_Context);",
        f'Результат = "OK: {_bsl_quote(process_id)[1:-1]}; backup=" + ds_BackupKey;',
    ])
    return "\n".join(lines)


def _business_process_table_part_query_bsl(main_processor_path, process_id, mobile_smarts_table_part, query_text, layer, node_id=""):
    processor = _absolute(main_processor_path, "main_processor_path")
    if not processor.lower().endswith(".epf"):
        raise ValueError("main_processor_path must point to an EPF file.")
    if layer not in ("custom", "overrides"):
        raise ValueError("layer must be custom or overrides.")
    table_part = str(mobile_smarts_table_part or "").strip()
    if not table_part:
        raise ValueError("mobile_smarts_table_part must not be empty.")
    settings_name = (
        "НастройкиБизнесПроцессов_Пользовательские"
        if layer == "custom"
        else "НастройкиБизнесПроцессов_ПользовательскиеНастройки"
    )
    getter = (
        "ГлЯдро_ПолучитьИзКэшаСтруктуруПользовательскихНастроекБизнесПроцессов"
        if layer == "custom"
        else "ГлЯдро_ПолучитьИзКэшаСтруктуруИзмененныхТиповыхНастроекБизнесПроцессов"
    )
    lines = [
        f"ds_Processor = ВнешниеОбработки.Создать({_bsl_quote(processor)});",
        'ds_Context = Новый Структура("ИдентификаторФормы,MSToken", Новый УникальныйИдентификатор(), ds_Processor.ГлЯдро_ПолучитьВременныйMSToken1C());',
        'ds_Interface = ds_Processor.ГлЯдро_ПолучитьДанныеИзХранилища1С("Cleverence_ТипИнтерфейса");',
        'Если ds_Interface <> "REST_API" Тогда ВызватьИсключение "Поддерживается только REST_API"; КонецЕсли;',
        'ds_Connection = ds_Processor.ГлЯдро_ПолучитьДанныеИзХранилища1С("Cleverence_ПараметрыПодключенияMS");',
        'ds_Context.Вставить("ТипИнтерфейса", ПоместитьВоВременноеХранилище(ds_Interface, ds_Context.ИдентификаторФормы));',
        'ds_Context.Вставить("ПараметрыПодключенияMS", ПоместитьВоВременноеХранилище(ds_Connection, ds_Context.ИдентификаторФормы));',
        'ds_Context.Вставить("REST_API_СтруктураПодключенияБазыMS", ПоместитьВоВременноеХранилище(ds_Connection, ds_Context.ИдентификаторФормы));',
        'ds_Processor.ГлЯдро_ПолучитьДанныеДляИнициализацииИзКэша("APA_MCP", ds_Context);',
        f"ds_Layer = ds_Processor.{getter}(ds_Context);",
        'ds_BackupKey = "Cleverence_AI_Backup_НастройкиБП_" + СтрЗаменить(Строка(Новый УникальныйИдентификатор()), "-", "_");',
        'ХранилищеОбщихНастроек.Сохранить(ds_BackupKey, "", ds_Layer);',
        "ds_Processes = ds_Layer.НастройкиБизнесПроцессов;",
        'Если ТипЗнч(ds_Processes) <> Тип("Массив") Тогда ВызватьИсключение "Настройки бизнес-процессов не найдены"; КонецЕсли;',
        f'ds_Matches = ds_Processor.ГлЯдро_НайтиВМассивеСтруктурПоОтбору(ds_Processes, Новый Структура("ID_БизнесПроцесса", {_bsl_quote(process_id)}));',
        'Если ds_Matches = Неопределено Тогда ВызватьИсключение "Бизнес-процесс не найден"; КонецЕсли;',
        "ds_Process = ds_Matches[0];",
        'Если НЕ ds_Process.Свойство("НастройкаВыгрузкиТЧ", ds_TableParts) ИЛИ ТипЗнч(ds_TableParts) <> Тип("Массив") Тогда ВызватьИсключение "НастройкаВыгрузкиТЧ не найдена"; КонецЕсли;',
        f'ds_TablePartMatches = ds_Processor.ГлЯдро_НайтиВМассивеСтруктурПоОтбору(ds_TableParts, Новый Структура("ТабличнаяЧастьДокументаMS", {_bsl_quote(table_part)}));',
        'Если ds_TablePartMatches = Неопределено Тогда ВызватьИсключение "Строка НастройкаВыгрузкиТЧ не найдена"; КонецЕсли;',
        "ds_TablePart = ds_TablePartMatches[0];",
        f'ds_TablePart.Вставить("ТекстЗапросаВыгрузкиНаТСД", {_bsl_multiline_string(query_text)});',
        "ds_Layer = ds_Processor.ГлЯдро_СкомпоноватьСтруктуруНастроекДляСохранения(ds_Processes, ds_Processor.ГлЯдро_ПолучитьВерсиюСтруктурыНастроекОбработки(), ds_Context);",
        f'ds_Processor.ГлЯдро_СохранитьНастройкуВБазеSMARTS({_bsl_quote(settings_name)}, ds_Layer, {_bsl_quote(node_id)}, ds_Context);',
        f'ds_Processor.ГлЯдро_ЗаписатьВКэшНастройкуSMARTS({_bsl_quote(settings_name)}, ds_Layer, ds_Context);',
        "ds_Processor.ГлЯдро_СобратьОбщуюСтруктуруБизнесПроцессов(ds_Context);",
        "ds_Processor.ГлЯдро_ВыгрузитьБизнесПроцессыВБазуSMARTS(ds_Context);",
        f'Результат = "OK: {_bsl_quote(process_id)[1:-1]}; table_part={_bsl_quote(table_part)[1:-1]}; backup=" + ds_BackupKey;',
    ]
    return "\n".join(lines)


def register_cleverence_1c_tools(mcp):
    read_only = {
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
    }
    writes = {
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": False,
    }

    @mcp.tool(annotations=read_only)
    def cleverence_describe_database(database_path: str, max_entries: int = 200) -> str:
        """Returns an inventory of a Cleverence database folder and its useful AI context sources."""
        try:
            database = _absolute(database_path, "database_path")
            if not os.path.isdir(database):
                return _json({"ok": False, "error": "database_path is not a directory."})
            entries = []
            for name in sorted(os.listdir(database)):
                path = os.path.join(database, name)
                entries.append({
                    "name": name,
                    "path": path,
                    "type": "directory" if os.path.isdir(path) else "file",
                    "size_bytes": os.path.getsize(path) if os.path.isfile(path) else None,
                    "recommended": name.lower() in {"1cconfigs.xml", "customsettings.xml", "default_customsettings.xml", "settings.xml"}
                    or name.lower().endswith((".epf", ".cfe", ".zip")),
                })
            limit = _clamp(max_entries, 1, 1000)
            return _json({"ok": True, "database_path": database, "total": len(entries), "entries": entries[:limit], "has_more": len(entries) > limit})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def cleverence_read_text(file_path: str, zip_entry: str = "", offset: int = 0, max_chars: int = 12000) -> str:
        """Reads a bounded fragment from text/XML/BSL/MSLX or a ZIP settings export."""
        try:
            text, source = _read_text(file_path, zip_entry)
            start = _clamp(offset, 0, len(text))
            size = _clamp(max_chars, 1, 100000)
            content = text[start:start + size]
            return _json({"ok": True, **source, "offset": start, "total_chars": len(text), "has_more": start + len(content) < len(text), "content": content})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def cleverence_search_context(folder_path: str, query: str, limit: int = 20, context_chars: int = 500, max_files: int = 1000) -> str:
        """Searches text/XML/BSL/MSLX and single-entry ZIP files below a Cleverence or extracted-source folder."""
        try:
            folder = _absolute(folder_path, "folder_path")
            matches = []
            scanned = 0
            skipped = 0
            for current_root, _, files in os.walk(folder):
                for name in files:
                    if scanned >= _clamp(max_files, 1, 10000) or len(matches) >= _clamp(limit, 1, 100):
                        break
                    path = os.path.join(current_root, name)
                    if os.path.splitext(name)[1].lower() not in TEXT_EXTENSIONS | {".zip"}:
                        continue
                    scanned += 1
                    try:
                        text, source = _read_text(path)
                    except Exception:
                        skipped += 1
                        continue
                    index = text.lower().find(query.lower())
                    if index >= 0:
                        width = _clamp(context_chars, 20, 4000)
                        matches.append({**source, "offset": index, "snippet": text[max(0, index - width):index + len(query) + width]})
                if scanned >= _clamp(max_files, 1, 10000) or len(matches) >= _clamp(limit, 1, 100):
                    break
            return _json({"ok": True, "folder_path": folder, "query": query, "scanned_files": scanned, "skipped_files": skipped, "matches": matches})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def index_1c_business_process_settings(database_path: str, document_type_name: str = "", include_mappings: bool = False) -> str:
        """Indexes Cleverence 1C business-process settings and their 1C to Mobile SMARTS document links."""
        try:
            index = _load_business_process_index(database_path)
            processes = [
                process for process in index["business_processes"]
                if _matches_document(process, document_type_name)
            ]
            if include_mappings is not True:
                processes = [
                    {
                        key: value
                        for key, value in process.items()
                        if key not in ("header_mappings", "table_parts", "properties")
                    } | {
                        "header_mapping_count": len(process["header_mappings"]),
                        "table_part_count": len(process["table_parts"]),
                    }
                    for process in processes
                ]
            return _json({
                "ok": True,
                "database_path": index["database_path"],
                "settings_path": index["settings_path"],
                "one_c_base_address": index["one_c_base_address"],
                "document_type_name": document_type_name,
                "business_process_count": len(processes),
                "business_processes": processes,
            })
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def describe_document_data_model(database_path: str, document_type_name: str, business_process_id: str = "") -> str:
        """Describes 1C and Mobile SMARTS document mappings for matching Cleverence business processes."""
        try:
            index = _load_business_process_index(database_path)
            processes = [
                process for process in index["business_processes"]
                if _matches_document(process, document_type_name)
                and _matches_process_id(process, business_process_id)
            ]
            return _json({
                "ok": True,
                "database_path": index["database_path"],
                "settings_path": index["settings_path"],
                "one_c_base_address": index["one_c_base_address"],
                "document_type_name": document_type_name,
                "business_process_id": business_process_id,
                "business_process_count": len(processes),
                "business_processes": processes,
            })
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def explain_variable_provenance(database_path: str, document_type_name: str, variable_name: str, business_process_id: str = "") -> str:
        """Explains where a Mobile SMARTS or 1C document field comes from in matching Cleverence business-process settings."""
        try:
            index = _load_business_process_index(database_path)
            matches = []
            for process in index["business_processes"]:
                if not _matches_document(process, document_type_name) or not _matches_process_id(process, business_process_id):
                    continue
                header_matches = [
                    mapping for mapping in process["header_mappings"]
                    if _mapping_matches(mapping, variable_name)
                ]
                table_matches = [
                    {
                        **table,
                        "column_matches": [
                            mapping for mapping in table["column_mappings"]
                            if _mapping_matches(mapping, variable_name)
                        ],
                    }
                    for table in process["table_parts"]
                    if any(_contains_variable(value, variable_name) for value in table["properties"].values())
                    or any(_mapping_matches(mapping, variable_name) for mapping in table["column_mappings"])
                ]
                if header_matches or table_matches:
                    matches.append({
                        "business_process_id": process["business_process_id"],
                        "business_process_name": process["name"],
                        "enabled": process["enabled"],
                        "one_c_source_document": process["one_c_source_document"],
                        "one_c_result_document": process["one_c_result_document"],
                        "mobile_smarts_document": process["mobile_smarts_document"],
                        "header_matches": header_matches,
                        "table_part_matches": table_matches,
                    })
            return _json({
                "ok": True,
                "database_path": index["database_path"],
                "settings_path": index["settings_path"],
                "one_c_base_address": index["one_c_base_address"],
                "document_type_name": document_type_name,
                "business_process_id": business_process_id,
                "variable_name": variable_name,
                "match_count": len(matches),
                "matches": matches,
            })
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def one_c_mcp_describe(endpoint_url: str, username: str = "", password: str = "", timeout_seconds: int = 30) -> str:
        """Describes a live 1C MCP endpoint and lists its dynamically registered tools."""
        try:
            server = _one_c_mcp_request(endpoint_url, username=username, password=password, timeout_seconds=timeout_seconds)
            tools = _one_c_mcp_request(endpoint_url, "tools/list", {}, username, password, timeout_seconds)
            return _json({
                "ok": True,
                "endpoint_url": endpoint_url,
                "server": server,
                "tools": tools.get("result", {}).get("tools", []),
            })
        except Exception as exc:
            return _json({"ok": False, "error": str(exc), "endpoint_url": endpoint_url})

    @mcp.tool(annotations=read_only)
    def cleverence_1c_list_storage_keys(endpoint_url: str, username: str = "", password: str = "", name_filter: str = "Cleverence_", limit: int = 300, timeout_seconds: int = 60) -> str:
        """Lists Cleverence cache keys stored inside 1C via a live APA MCP endpoint."""
        try:
            serialized = _read_one_c_storage_setting(endpoint_url, "Cleverence_КлючиНастроек", username, password, timeout_seconds)
            keys = [
                key for key in _internal_string_values(serialized)
                if not name_filter or name_filter.casefold() in key.casefold()
            ]
            max_items = _clamp(limit, 1, 2000)
            return _json({
                "ok": True,
                "endpoint_url": endpoint_url,
                "name_filter": name_filter,
                "total": len(keys),
                "keys": keys[:max_items],
                "has_more": len(keys) > max_items,
            })
        except Exception as exc:
            return _json({"ok": False, "error": str(exc), "endpoint_url": endpoint_url})

    @mcp.tool(annotations=read_only)
    def cleverence_1c_read_storage_setting(endpoint_url: str, setting_key: str, username: str = "", password: str = "", max_chars: int = 50000, timeout_seconds: int = 60) -> str:
        """Reads one non-secret Cleverence cache value stored inside 1C via a live APA MCP endpoint."""
        try:
            key = str(setting_key or "").strip()
            blocked_parts = ("парол", "token", "токен", "параметрыподключения", "строкаподключения")
            if not key.startswith("Cleverence_"):
                return _json({"ok": False, "blocked": True, "error": "Only Cleverence_ storage keys are allowed."})
            if any(part in key.casefold() for part in blocked_parts):
                return _json({"ok": False, "blocked": True, "error": "The requested key may contain credentials or tokens."})
            serialized = _read_one_c_storage_setting(endpoint_url, key, username, password, timeout_seconds)
            size = _clamp(max_chars, 1, 500000)
            return _json({
                "ok": True,
                "endpoint_url": endpoint_url,
                "setting_key": key,
                "total_chars": len(serialized),
                "has_more": len(serialized) > size,
                "serialized_value": serialized[:size],
            })
        except Exception as exc:
            return _json({"ok": False, "error": str(exc), "endpoint_url": endpoint_url, "setting_key": setting_key})

    @mcp.tool(annotations=read_only)
    def cleverence_1c_business_process_context(endpoint_url: str, username: str = "", password: str = "", database_id: str = "", include_values: bool = False, max_chars_per_value: int = 30000, timeout_seconds: int = 60) -> str:
        """Returns live 1C cache keys and optionally values relevant to Cleverence business-process setup."""
        try:
            serialized = _read_one_c_storage_setting(endpoint_url, "Cleverence_КлючиНастроек", username, password, timeout_seconds)
            markers = (
                "настройкибизнеспроцессов",
                "настройкиотборовузлов",
                "произвольныекоды",
                "глобальныепараметры",
            )
            keys = [
                key for key in _internal_string_values(serialized)
                if key.startswith("Cleverence_")
                and any(marker in key.casefold() for marker in markers)
                and (not database_id or database_id.casefold() in key.casefold())
            ]
            result = {
                "ok": True,
                "endpoint_url": endpoint_url,
                "database_id": database_id,
                "key_count": len(keys),
                "keys": keys,
            }
            if include_values is True:
                size = _clamp(max_chars_per_value, 1, 200000)
                result["values"] = {
                    key: {
                        "total_chars": len(value),
                        "has_more": len(value) > size,
                        "serialized_value": value[:size],
                    }
                    for key in keys
                    for value in [_read_one_c_storage_setting(endpoint_url, key, username, password, timeout_seconds)]
                }
            return _json(result)
        except Exception as exc:
            return _json({"ok": False, "error": str(exc), "endpoint_url": endpoint_url})

    @mcp.tool(annotations=writes)
    def cleverence_1c_upsert_custom_business_process(endpoint_url: str, main_processor_path: str, business_process_json: str, username: str = "", password: str = "", timeout_seconds: int = 120, confirm: bool = False) -> str:
        """Creates or replaces a custom Cleverence business process through the main EPF REST_API workflow."""
        try:
            process = _load_json_dict(business_process_json, "business_process_json")
            process.setdefault("ЭтоТиповойБизнесПроцесс", False)
            _validate_business_process_updates(process, require_identity=True)
            process_id = str(process["ID_БизнесПроцесса"]).strip()
            code = _business_process_bsl(main_processor_path, process_id, process, "custom")
            if confirm is not True:
                return _json({
                    "ok": False,
                    "blocked": True,
                    "message": "Set confirm=true to create or replace the custom business process.",
                    "business_process_id": process_id,
                    "field_names": sorted(process),
                    "generated_bsl_chars": len(code),
                })
            result = _one_c_mcp_call_tool(endpoint_url, "testbslcode", {"code": code}, username, password, timeout_seconds)
            text = _one_c_mcp_text(result)
            return _json({"ok": text.startswith("OK:"), "business_process_id": process_id, "result": text})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=writes)
    def cleverence_1c_patch_business_process(endpoint_url: str, main_processor_path: str, business_process_id: str, updates_json: str, username: str = "", password: str = "", node_id: str = "", standard_process: bool = False, timeout_seconds: int = 120, confirm: bool = False) -> str:
        """Updates selected Cleverence business-process fields through the main EPF REST_API workflow."""
        try:
            process_id = str(business_process_id or "").strip()
            if not process_id.startswith("BP"):
                return _json({"ok": False, "error": "business_process_id must start with BP."})
            updates = _load_json_dict(updates_json, "updates_json")
            if "ID_БизнесПроцесса" in updates and updates["ID_БизнесПроцесса"] != process_id:
                return _json({"ok": False, "error": "ID_БизнесПроцесса cannot be changed."})
            updates["ID_БизнесПроцесса"] = process_id
            _validate_business_process_updates(updates)
            layer = "overrides" if standard_process is True or str(node_id or "").strip() else "custom"
            code = _business_process_bsl(main_processor_path, process_id, updates, layer, str(node_id or "").strip())
            if confirm is not True:
                return _json({
                    "ok": False,
                    "blocked": True,
                    "message": "Set confirm=true to update the business process.",
                    "business_process_id": process_id,
                    "layer": layer,
                    "node_id": node_id,
                    "field_names": sorted(updates),
                    "generated_bsl_chars": len(code),
                })
            result = _one_c_mcp_call_tool(endpoint_url, "testbslcode", {"code": code}, username, password, timeout_seconds)
            text = _one_c_mcp_text(result)
            return _json({"ok": text.startswith("OK:"), "business_process_id": process_id, "layer": layer, "node_id": node_id, "result": text})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=writes)
    def cleverence_1c_patch_business_process_table_part_query(endpoint_url: str, main_processor_path: str, business_process_id: str, query_text: str, mobile_smarts_table_part: str = "СтрокиПлан", username: str = "", password: str = "", node_id: str = "", standard_process: bool = False, timeout_seconds: int = 120, confirm: bool = False) -> str:
        """Updates ТекстЗапросаВыгрузкиНаТСД in one НастройкаВыгрузкиТЧ row selected by ТабличнаяЧастьДокументаMS."""
        try:
            process_id = str(business_process_id or "").strip()
            if not process_id.startswith("BP"):
                return _json({"ok": False, "error": "business_process_id must start with BP."})
            table_part = str(mobile_smarts_table_part or "").strip()
            if not table_part:
                return _json({"ok": False, "error": "mobile_smarts_table_part must not be empty."})
            layer = "overrides" if standard_process is True or str(node_id or "").strip() else "custom"
            code = _business_process_table_part_query_bsl(main_processor_path, process_id, table_part, str(query_text or ""), layer, str(node_id or "").strip())
            if confirm is not True:
                return _json({
                    "ok": False,
                    "blocked": True,
                    "message": "Set confirm=true to update the nested НастройкаВыгрузкиТЧ row.",
                    "business_process_id": process_id,
                    "layer": layer,
                    "node_id": node_id,
                    "path": f"НастройкаВыгрузкиТЧ[{table_part}].ТекстЗапросаВыгрузкиНаТСД",
                    "query_chars": len(str(query_text or "")),
                    "generated_bsl_chars": len(code),
                })
            result = _one_c_mcp_call_tool(endpoint_url, "testbslcode", {"code": code}, username, password, timeout_seconds)
            text = _one_c_mcp_text(result)
            return _json({"ok": text.startswith("OK:"), "business_process_id": process_id, "layer": layer, "node_id": node_id, "table_part": table_part, "result": text})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=writes)
    def cleverence_replace_text(file_path: str, old_text: str, new_text: str, expected_replacements: int = 1, confirm: bool = False) -> str:
        """Replaces exact text in an extracted text/XML/BSL source and creates a .bak file."""
        try:
            if confirm is not True:
                return _json({"ok": False, "blocked": True, "error": "Set confirm=true to write the file."})
            path = _absolute(file_path, "file_path")
            if os.path.splitext(path)[1].lower() not in TEXT_EXTENSIONS:
                return _json({"ok": False, "error": "Only extracted text/XML/BSL/MSLX files are editable."})
            if not old_text:
                return _json({"ok": False, "error": "old_text must not be empty."})
            text, _ = _read_text(path)
            actual = text.count(old_text)
            if actual != int(expected_replacements):
                return _json({"ok": False, "blocked": True, "error": "Replacement count mismatch.", "actual": actual, "expected": int(expected_replacements)})
            backup = path + ".bak"
            shutil.copy2(path, backup)
            with open(path, "w", encoding="utf-8-sig", newline="") as target:
                target.write(text.replace(old_text, new_text))
            return _json({"ok": True, "file_path": path, "backup_path": backup, "replacements": actual})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def one_c_dump_external_processor(input_file: str, output_dir: str, infobase_path: str, v8_path: str = "", username: str = "", password: str = "", source_format: str = "Hierarchical", timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> str:
        """Dumps an EPF or ERF file to editable XML/BSL sources using 1C Designer."""
        try:
            source = _absolute(input_file, "input_file")
            output = _absolute(output_dir, "output_dir", must_exist=False)
            if not source.lower().endswith((".epf", ".erf")) or source_format not in ("Hierarchical", "Plain"):
                return _json({"ok": False, "error": "Use EPF/ERF input and Hierarchical or Plain source_format."})
            os.makedirs(output, exist_ok=True)
            result = _run_designer(["/DumpExternalDataProcessorOrReportToFiles", output, source, "-Format", source_format], infobase_path, v8_path, username, password, timeout_seconds)
            return _json({**result, "input_file": source, "output_dir": output})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=writes)
    def one_c_build_external_processor(source_file: str, output_file: str, infobase_path: str, v8_path: str = "", username: str = "", password: str = "", timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS, confirm: bool = False) -> str:
        """Builds an EPF or ERF file from XML/BSL sources. Set confirm=true to create or replace output_file."""
        try:
            if confirm is not True:
                return _json({"ok": False, "blocked": True, "error": "Set confirm=true to build output_file."})
            source = _absolute(source_file, "source_file")
            output = _absolute(output_file, "output_file", must_exist=False)
            os.makedirs(os.path.dirname(output), exist_ok=True)
            result = _run_designer(["/LoadExternalDataProcessorOrReportFromFiles", source, output], infobase_path, v8_path, username, password, timeout_seconds)
            return _json({**result, "source_file": source, "output_file": output})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=writes)
    def one_c_load_extension_file(input_file: str, extension_name: str, infobase_path: str, v8_path: str = "", username: str = "", password: str = "", timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS, confirm: bool = False) -> str:
        """Loads a CFE file into an infobase extension. Set confirm=true; use only an approved test base."""
        try:
            if confirm is not True:
                return _json({"ok": False, "blocked": True, "error": "Set confirm=true to load CFE into the infobase."})
            source = _absolute(input_file, "input_file")
            if not source.lower().endswith(".cfe") or not extension_name.strip():
                return _json({"ok": False, "error": "Use a .cfe input_file and non-empty extension_name."})
            return _json({**_run_designer(["/LoadCfg", source, "-Extension", extension_name], infobase_path, v8_path, username, password, timeout_seconds), "input_file": source, "extension_name": extension_name})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=read_only)
    def one_c_dump_extension_sources(extension_name: str, output_dir: str, infobase_path: str, v8_path: str = "", username: str = "", password: str = "", source_format: str = "Hierarchical", timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS) -> str:
        """Dumps an extension installed in an infobase to editable XML/BSL sources."""
        try:
            output = _absolute(output_dir, "output_dir", must_exist=False)
            if not extension_name.strip() or source_format not in ("Hierarchical", "Plain"):
                return _json({"ok": False, "error": "Use non-empty extension_name and Hierarchical or Plain source_format."})
            os.makedirs(output, exist_ok=True)
            return _json({**_run_designer(["/DumpConfigToFiles", output, "-Format", source_format, "-Extension", extension_name], infobase_path, v8_path, username, password, timeout_seconds), "extension_name": extension_name, "output_dir": output})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})

    @mcp.tool(annotations=writes)
    def one_c_build_extension_file(source_dir: str, output_file: str, extension_name: str, infobase_path: str, v8_path: str = "", username: str = "", password: str = "", source_format: str = "Hierarchical", timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS, confirm: bool = False) -> str:
        """Loads extension XML/BSL sources into an approved test base and exports a CFE file."""
        try:
            if confirm is not True:
                return _json({"ok": False, "blocked": True, "error": "Set confirm=true to load sources and export CFE."})
            source = _absolute(source_dir, "source_dir")
            output = _absolute(output_file, "output_file", must_exist=False)
            if not os.path.isdir(source) or not output.lower().endswith(".cfe") or source_format not in ("Hierarchical", "Plain") or not extension_name.strip():
                return _json({"ok": False, "error": "Use source directory, .cfe output, extension name and valid source_format."})
            load_result = _run_designer(["/LoadConfigFromFiles", source, "-Format", source_format, "-Extension", extension_name], infobase_path, v8_path, username, password, timeout_seconds)
            if not load_result["ok"]:
                return _json({**load_result, "stage": "load_sources"})
            os.makedirs(os.path.dirname(output), exist_ok=True)
            export_result = _run_designer(["/DumpCfg", output, "-Extension", extension_name], infobase_path, v8_path, username, password, timeout_seconds)
            return _json({**export_result, "stage": "export_cfe", "source_dir": source, "output_file": output, "extension_name": extension_name})
        except Exception as exc:
            return _json({"ok": False, "error": str(exc)})
