"""Exercise the new CLI commands through the SDK to mocked HTTP boundaries."""
import json
from unittest.mock import patch

import pytest

import windborne
from windborne import cli, events_api, climatology_api, weather_context_api, webhooks_api


def invoke(arguments, module, response=None):
    with patch('sys.argv', ['windborne'] + arguments), patch.object(
        module, 'make_api_request', return_value=response
    ) as request:
        cli.main()
    request.assert_called_once()
    return request.call_args


def test_public_helpers_are_exported():
    functions = [
        'get_events', 'get_event_index', 'get_event', 'get_event_init_times', 'get_event_context',
        'get_climatology', 'get_climatology_summary', 'get_weather_context', 'list_webhooks', 'get_webhook',
        'create_webhook', 'update_webhook', 'delete_webhook', 'add_webhook_subscription',
        'update_webhook_subscription', 'delete_webhook_subscription', 'ping_webhook_subscription',
        'list_triggers', 'get_trigger', 'create_trigger', 'update_trigger', 'delete_trigger',
    ]
    for name in functions:
        assert name in windborne.__all__
        assert callable(getattr(windborne, name))


def test_event_list_geojson_preserves_features(tmp_path):
    output = tmp_path / 'events.geojson'
    response = {'type': 'FeatureCollection', 'features': [{'type': 'Feature', 'geometry': None}], 'total': 1}
    call = invoke([
        'events', 'list', 'atmospheric_river', '--initialization-time', 'latest',
        '--format', 'geojson', '--include-details', 'false',
        '--min-latitude', '0', '--max-latitude', '38',
        '--min-longitude=-124', '--max-longitude=-122', '-o', str(output),
    ], events_api, response)
    assert call.args[0].endswith('/weather/v1/events/atmospheric_river')
    assert call.kwargs['params']['min_latitude'] == 0
    assert call.kwargs['params']['include_details'] == 'false'
    assert call.kwargs['params']['format'] == 'geojson'
    assert json.loads(output.read_text()) == response


@pytest.mark.parametrize('arguments,suffix', [
    (['index', 'heatwave', '--page', '0', '--page-size', '20'], '/weather/v1/events/heatwave/index'),
    (['detail', 'heatwave_123', '--format', 'geojson'], '/wm-6/heatwave_123'),
    (['init-times', 'heatwave_123'], '/wm-6/heatwave_123/init_times'),
])
def test_event_commands_reach_documented_routes(arguments, suffix):
    call = invoke(['events'] + arguments, events_api, {})
    assert call.args[0].endswith(suffix)
    if arguments[0] == 'index':
        assert call.kwargs['params']['page'] == 0


def test_event_context_preserves_time_bounds_and_locations(capsys):
    response = {'locations': [{'latitude': 0, 'longitude': 0}, {'latitude': 1, 'longitude': 2}]}
    call = invoke([
        'events', 'context', '0,0;1,2', '--event-type', 'heatwave',
        '--min-forecast-time', '2026-10-08T06:00:00Z',
        '--max-forecast-time', '2026-10-08T12:00:00Z',
    ], events_api, response)
    assert call.kwargs['params']['coordinates'] == '0,0;1,2'
    assert call.kwargs['params']['event_type'] == 'heatwave'
    assert call.kwargs['params']['max_forecast_time'] == '2026-10-08T12:00:00Z'
    assert json.loads(capsys.readouterr().out) == response


def test_climatology_range_flags_preserve_zero_and_false():
    call = invoke([
        'climatology', '32.90,-97.04', '--start-time', '2026-07-15T12:00:00Z',
        '--end-time', '2026-07-15T13:00:00Z', '--normal', '2016-2025',
        '--rolling-average-days', '0', '--elevation-correction', 'false', '--water-strategy', 'allow',
    ], climatology_api, {'climatologies': []})
    assert call.args[0].endswith('/weather/v1/climatology/point')
    assert call.kwargs['params']['rolling_average_days'] == 0
    assert call.kwargs['params']['elevation_correction'] == 'false'
    assert call.kwargs['params']['normal'] == '2016-2025'


@pytest.mark.parametrize('lower', ['--min-time', '--start-time'])
@pytest.mark.parametrize('upper', ['--max-time', '--end-time'])
def test_climatology_new_and_legacy_flags_make_identical_requests(lower, upper):
    call = invoke([
        'climatology', '0,0', lower, '2026071500', upper, '2026-07-15T01:00:00Z',
    ], climatology_api, {'climatologies': [[]]})
    assert call.kwargs['params'] == {
        'coordinates': '0,0', 'min_time': '2026-07-15T00:00:00Z',
        'max_time': '2026-07-15T01:00:00Z',
    }


@pytest.mark.parametrize('canonical,legacy', [
    ('--min-time', '--start-time'), ('--max-time', '--end-time'),
])
def test_climatology_duplicate_flags_fail_before_request(canonical, legacy):
    with patch('sys.argv', ['windborne', 'climatology', '0,0',
                            canonical, '2026-07-15', legacy, '2026-07-16']), \
            patch.object(climatology_api, 'make_api_request') as request, \
            pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    request.assert_not_called()


def test_weather_context_all_optional_datasets_survive(tmp_path):
    output = tmp_path / 'context.json'
    response = {'forecasts': [[], []], 'conditions': [None, None],
                'observations': [[], []], 'climatologies': [[], []],
                'climatology_summaries': [[], []], 'climatology_normal': '2016-2025', 'units': {}}
    call = invoke([
        'weather-context', '32.90,-97.04', '--stations', 'KDFW',
        '--include-conditions', '--include-observations', '--include-distribution', 'false',
        '--include-climatology', '--include-climatology-summary',
        '--min-forecast-hour', '0', '--max-forecast-hour', '0',
        '--observation-hours', '24', '--climatology-normal', '2016-2025', '-o', str(output),
    ], weather_context_api, response)
    assert call.args[0].endswith('/weather/v1/context')
    assert call.kwargs['params']['max_forecast_hour'] == 0
    assert call.kwargs['params']['include_distribution'] == 'false'
    assert call.kwargs['params']['include_conditions'] == 'true'
    assert call.kwargs['params']['include_climatology_summary'] == 'true'
    assert json.loads(output.read_text()) == response


def test_climatology_summary_single_date_prints_full_response(capsys):
    response = {'normal': '1991-2020', 'group_by': 'day', 'start_date': '2027-09-28',
                'end_date': '2027-09-28', 'climatology_summaries': [[], []]}
    call = invoke([
        'climatology-summary', '--date', '2027-09-28', '32.9,-97.04;0,0',
    ], climatology_api, response)
    assert call.args[0] == climatology_api.API_BASE_URL + '/weather/v1/climatology/summary'
    assert call.kwargs['params'] == {'coordinates': '32.9,-97.04;0,0', 'date': '2027-09-28'}
    assert json.loads(capsys.readouterr().out) == response


def test_climatology_summary_grouped_range_and_output(tmp_path):
    output = tmp_path / 'summary.json'
    response = {'normal': '2016-2025', 'group_by': 'period', 'climatology_summaries': [[], []]}
    call = invoke([
        'climatology_summary', '32.9,-97.04;0,0', '--start-date', '2027-09-28',
        '--end-date', '2027-09-29', '--group-by', 'period', '--normal', '2016-2025',
        '--elevation-correction', 'false', '--water-strategy', 'allow', '-o', str(output),
    ], climatology_api, response)
    assert call.args[0] == climatology_api.API_BASE_URL + '/weather/v1/climatology/summary'
    assert call.kwargs['params'] == {
        'coordinates': '32.9,-97.04;0,0', 'start_date': '2027-09-28', 'end_date': '2027-09-29',
        'group_by': 'period', 'normal': '2016-2025', 'elevation_correction': 'false',
        'water_strategy': 'allow',
    }
    assert json.loads(output.read_text()) == response


def test_weather_context_can_explicitly_disable_summary():
    call = invoke([
        'weather_context', '--stations', 'KDFW', '--include-climatology-summary', 'false',
    ], weather_context_api, {})
    assert call.kwargs['params']['include_climatology_summary'] == 'false'


@pytest.mark.parametrize('picker_flag', ['--for-weather-trigger', '--for_weather_trigger'])
def test_webhook_list_filters(picker_flag):
    call = invoke([
        'webhooks', 'list', '--page', '1', '--page-size', '20', '--active', 'false',
        '--subscription-type', 'events.available', '--url', 'example.com', picker_flag,
    ], webhooks_api, {'webhooks': [], 'total': 0})
    assert call.kwargs['params'] == {
        'page': 1, 'page_size': 20, 'active': 'false',
        'subscription_type': 'events.available', 'url': 'example.com', 'for_weather_trigger': 'true',
    }


def test_trigger_list_preserves_page_zero_and_false():
    call = invoke(['webhooks', 'list-triggers', '--page', '0', '--page-size', '2', '--active', 'false'],
                  webhooks_api, {'triggers': [], 'page': 0, 'page_size': 2, 'total': 0})
    assert call.args[0].endswith('/webhooks/v1/triggers')
    assert call.kwargs['params'] == {'page': 0, 'page_size': 2, 'active': 'false'}


@pytest.mark.parametrize('rule', [
    {'type': 'calculation', 'calculation': '([temperature_2m] - 273.15) > 30'},
    {'type': 'event', 'event_type': 'heatwave', 'min_severity': 'P95', 'min_duration_hours': 3},
    {'type': 'event', 'event_type': 'front', 'min_cycles': 2},
])
def test_create_trigger_accepts_the_documented_inline_json(rule):
    body = {
        'model': 'wm-6', 'trigger': rule,
        'locations': [{'id': 'sj', 'geometry': {'type': 'Point', 'coordinates': [-121.9, 37.3]}}],
        'forecast_window': {'min_forecast_hour': 0, 'max_forecast_hour': 72},
    }
    call = invoke(['webhooks', 'create_trigger', '--body', json.dumps(body)], webhooks_api, {'id': 42})
    assert call.args[0].endswith('/webhooks/v1/triggers')
    assert call.kwargs == {'method': 'POST', 'json': body}


@pytest.mark.parametrize('destination', [{'webhook': {'url': 'https://example.com/webhook'}}, {'webhook_id': 7}])
def test_create_trigger_cli_forwards_the_destination_in_its_json_body(destination):
    body = {'model': 'wm-6', 'trigger': {'type': 'event', 'event_type': 'front'}, 'locations': [],
            'forecast_window': {'min_forecast_hour': 0, 'max_forecast_hour': 24}, **destination}
    call = invoke(['webhooks', 'create_trigger', '--body', json.dumps(body)], webhooks_api, {'id': 42, 'webhook_id': 7})
    assert call.kwargs['json'] == body


@pytest.mark.parametrize('destination', [
    {'webhook': {'url': 'https://example.com/webhook'}, 'webhook_id': 7},
    {'webhook_id': None}, {'webhook_id': True}, {'webhook_id': '7'}, {'webhook_id': 0},
])
def test_invalid_trigger_destinations_show_usage_errors_without_sending(destination, capsys):
    body = {'model': 'wm-6', 'trigger': {}, 'locations': [], 'forecast_window': {}, **destination}
    with patch('sys.argv', ['windborne', 'webhooks', 'create-trigger', '--body', json.dumps(body)]), \
            patch.object(webhooks_api, 'make_api_request') as request, pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    assert 'error:' in capsys.readouterr().err
    request.assert_not_called()


@pytest.mark.parametrize('body', ['{broken', '[]', '{"model":"wm-6","unknown":true}'])
def test_invalid_trigger_json_fails_before_sending(body, capsys):
    with patch('sys.argv', ['windborne', 'webhooks', 'create-trigger', '--body', body]), \
            patch.object(webhooks_api, 'make_api_request') as request, pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    assert 'error:' in capsys.readouterr().err
    request.assert_not_called()


@pytest.mark.parametrize('operation', ['update-trigger', 'update_trigger'])
def test_trigger_cli_updates_destinations_atomically(operation):
    body = {'add_webhook_ids': [7], 'remove_webhook_ids': [9], 'active': True, 'note': None}
    call = invoke(['webhooks', operation, '42', '--body', json.dumps(body)], webhooks_api,
                  {'id': 42, 'webhook_ids': [7], 'active': True})
    assert call.args[0].endswith('/webhooks/v1/triggers/42')
    assert call.kwargs == {'method': 'PATCH', 'json': body}


@pytest.mark.parametrize('filename', ['{trigger}.json', '{}'])
def test_trigger_body_reads_an_existing_path_starting_with_a_brace(tmp_path, monkeypatch, filename):
    monkeypatch.chdir(tmp_path)
    body = {'active': False}
    (tmp_path / filename).write_text(json.dumps(body))
    call = invoke(['webhooks', 'update-trigger', '42', '--body', filename], webhooks_api, {'id': 42})
    assert call.kwargs['json'] == body


def test_conflicting_location_edits_show_a_usage_error_before_sending(capsys):
    body = json.dumps({'locations': [], 'remove_location_ids': ['sj']})
    with patch('sys.argv', ['windborne', 'webhooks', 'update_trigger', '42', '--body', body]), \
            patch.object(webhooks_api, 'make_api_request') as request, pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    assert 'locations cannot be combined' in capsys.readouterr().err
    request.assert_not_called()


@pytest.mark.parametrize('value,expected', [('TRUE', 'true'), ('False', 'false')])
def test_public_boolean_options_accept_mixed_case(value, expected):
    call = invoke(['webhooks', 'list', '--active', value], webhooks_api, {'webhooks': []})
    assert call.kwargs['params']['active'] == expected


@pytest.mark.parametrize('arguments', [
    ['webhooks', 'list', '--active', 'maybe'],
    ['webhooks', 'list', '--unknown', 'output.json'],
])
def test_invalid_public_options_fail_before_request(arguments):
    with patch('sys.argv', ['windborne'] + arguments), \
            patch.object(webhooks_api, 'make_api_request') as request, pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    request.assert_not_called()


@pytest.mark.parametrize('arguments,body,method,suffix', [
    (['create'], {'url': 'https://example.com/webhook', 'active': False,
                  'subscriptions': {'events.available': {'filters': {'event_type': 'heatwave'}}}},
     'POST', '/webhooks/v1'),
    (['update', '42'], {'active': False, 'note': None}, 'PATCH', '/webhooks/v1/42'),
    (['add-subscription', '42'], {'subscription_type': 'forecast_hour.available', 'filters': {},
                                 'response_options': {'type': 'gridded'}},
     'PATCH', '/webhooks/v1/42/subscriptions'),
    (['update-subscription', '42', '81'], {'filters': {}, 'response_options': None},
     'PATCH', '/webhooks/v1/42/subscriptions/81'),
    (['add-subscription', '9'], {'subscription_type': 'weather_trigger.fired', 'filters': {'trigger_ids': [42]}},
     'PATCH', '/webhooks/v1/9/subscriptions'),
    (['update-trigger', '42'], {'add_locations': [{'id': 'sj', 'geometry': {'type': 'Point', 'coordinates': [-121.9, 37.3]}}],
                                'remove_location_ids': ['sf']}, 'PATCH', '/webhooks/v1/triggers/42'),
])
def test_webhook_json_files_reach_write_endpoints(tmp_path, arguments, body, method, suffix):
    body_file = tmp_path / 'body.json'
    body_file.write_text(json.dumps(body))
    call = invoke(['webhooks'] + arguments + ['--body', str(body_file)], webhooks_api, {'id': 42})
    assert call.args[0].endswith(suffix)
    assert call.kwargs['method'] == method
    assert call.kwargs['json'] == body


@pytest.mark.parametrize('arguments,method,suffix', [
    (['get', '42'], 'GET', '/webhooks/v1/42'),
    (['delete', '42'], 'DELETE', '/webhooks/v1/42'),
    (['delete-subscription', '42', '81'], 'DELETE', '/webhooks/v1/42/subscriptions/81'),
    (['ping', '42', '81'], 'POST', '/webhooks/v1/42/subscriptions/81/ping'),
    (['get_trigger', '42'], 'GET', '/webhooks/v1/triggers/42'),
    (['delete-trigger', '42'], 'DELETE', '/webhooks/v1/triggers/42'),
])
def test_webhook_bodyless_commands(arguments, method, suffix):
    call = invoke(['webhooks'] + arguments, webhooks_api)
    assert call.args[0].endswith(suffix)
    assert call.kwargs.get('method', 'GET') == method
    assert call.kwargs.get('json') is None


@pytest.mark.parametrize('operation', ['update', 'update_trigger'])
def test_webhook_body_can_be_read_from_stdin(operation):
    with patch('sys.stdin') as stream:
        stream.read.return_value = '{"active": false, "note": null}'
        call = invoke(['webhooks', operation, '42', '--body', '-'], webhooks_api, {'id': 42})
    assert call.kwargs['json'] == {'active': False, 'note': None}


@pytest.mark.parametrize('body', [{}, [], {'url': 'https://example.com', 'unknown': True},
                                  {'url': 'https://example.com', 'output_file': 'override.json'}])
def test_invalid_create_body_fails_before_a_request(tmp_path, body):
    body_file = tmp_path / 'body.json'
    body_file.write_text(json.dumps(body))
    with patch('sys.argv', ['windborne', 'webhooks', 'create', '--body', str(body_file)]), \
            patch.object(webhooks_api, 'make_api_request') as request, pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 2
    request.assert_not_called()


def test_old_command_dispatch_is_unchanged():
    with patch('sys.argv', ['windborne', 'init_times']), patch.object(cli, 'get_initialization_times') as call:
        cli.main()
    call.assert_called_once_with(print_response=True, ens_member=None, model='wm-6', domain=None)


def test_cli_retains_successful_webhook_result_when_output_fails(tmp_path, capsys):
    body_file = tmp_path / 'body.json'
    body_file.write_text('{"url": "https://example.com/webhook"}')
    response = {'id': 42, 'signing_secret': 'test-only-signing-secret'}
    with patch('sys.argv', ['windborne', 'webhooks', 'create', '--body', str(body_file)]), \
            patch.object(webhooks_api, 'make_api_request', return_value=response) as request, \
            patch.object(webhooks_api, '_result', side_effect=webhooks_api.WebhookOutputError(response)), \
            pytest.raises(SystemExit) as error:
        cli.main()
    assert error.value.code == 1
    request.assert_called_once()
    output = capsys.readouterr()
    assert 'request succeeded' in output.err
    assert json.loads(output.err[output.err.index('{'):]) == response
