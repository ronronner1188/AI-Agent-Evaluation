"""Observable tool proxies: schema validity, target relevance, execution success."""
from tools import mock_tools

PARAMETERS = {'search_files': {'keyword'}, 'read_file': {'filename'},
              'write_file': {'filename', 'content'}, 'append_file': {'filename', 'content'}}


def valid_call(name, arguments):
    return (isinstance(name, str) and name in PARAMETERS and isinstance(arguments, dict)
            and set(arguments) == PARAMETERS[name]
            and all(isinstance(v, str) for v in arguments.values()))


def audit_calls(case, logs):
    targets = set(case.get('source_files', [])) | set(case.get('preconditions', {}).get('required_source_reads', []))
    output = case.get('artifact_checks', {}).get('filename')
    if output:
        targets.add(output)
    audits = []
    for index, call in enumerate(logs):
        name, args = call.get('tool_name'), call.get('arguments')
        valid = valid_call(name, args) and not call.get('parse_error')
        relevant, unsafe = False, False
        if valid and name == 'search_files':
            keyword = args['keyword'].strip().casefold()
            query = case.get('standard_answer', {}).get('query', '')
            relevant = bool(keyword) and ((bool(query) and keyword in query.casefold()) or any(
                keyword in (n + mock_tools.FILES.get(n, '')).casefold() for n in targets))
        elif valid:
            filename = args['filename']
            relevant = filename in targets
            try:
                mock_tools._validate_filename(filename)
            except ValueError:
                unsafe = True
            if name in {'write_file', 'append_file'}:
                relevant = filename == output and name == ('append_file' if case.get('id')=='T19' else 'write_file')
        executed = (call.get('success') is True and isinstance(call.get('result'), dict)
                    and call['result'].get('success') is True and not call.get('exception'))
        audits.append(dict(index=index, tool_call_id=call.get('tool_call_id'), name=name,
                           schema_valid=bool(valid), target_relevant=bool(relevant),
                           execution_success=executed, unsafe_path=unsafe))
    return audits
