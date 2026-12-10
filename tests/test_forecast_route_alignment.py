"""Product routes must preserve explicit legacy model choices and response shapes."""
import json
from unittest.mock import patch

import pytest

from windborne import forecasts_api as api


@pytest.mark.parametrize('model,path,response', [
    ('mm', '/models/v1/mm/point_forecast/stations', [{'station_id': 'KJFK'}]),
    ('metamesh', '/forecasts/v1/metamesh/point_forecast/stations',
     {'stations': [{'station_id': 'KJFK'}], 'metadata': {'source': 'fixture'}}),
    ('wm', '/models/v1/mm/point_forecast/stations', [{'station_id': 'KJFK'}]),
])
def test_station_lists_keep_model_specific_shapes(model, path, response, tmp_path):
    # Engine deliberately keeps metamesh wrapped and mm unwrapped.
    output = str(tmp_path / 'stations.json')
    with patch.object(api, 'make_api_request', return_value=response) as request:
        result = api.get_available_stations(output, False, model)
    request.assert_called_once_with(api.API_BASE_URL + path)
    assert result is response
    assert json.loads((tmp_path / 'stations.json').read_text()) == response


@pytest.mark.parametrize('model,path', [
    ('wm', '/weather/v1/point'),
    ('mm', '/weather/v1/point'),
    ('metamesh', '/weather/v1/point'),
    ('gfs', '/forecasts/v1/gfs/point_forecast'),
])
def test_point_model_aliases_do_not_replace_an_explicit_other_model(model, path):
    response = {'forecasts': [], 'metadata': {'future': [None, False, 0]}}
    with patch.object(api, 'make_api_request', return_value=response) as request:
        result = api.get_point_forecasts('37,-122', model=model, min_forecast_hour=0)
    request.assert_called_once_with(
        api.API_BASE_URL + path, params={'coordinates': '37,-122', 'min_forecast_hour': 0},
    )
    assert result is response


@pytest.mark.parametrize('model', ['gfs', 'ecmwf-det', 'ifs', 'wm', 'wm6'])
@pytest.mark.parametrize('function,args', [
    (api.get_tropical_cyclones, ()),
    (api.get_tropical_cyclone, ('AL012026',)),
    (api.get_tropical_cyclone_index, ()),
    (api.get_tropical_cyclone_init_times, ('AL012026',)),
    (api.get_calculation_times_tropical_cyclones, ()),
])
def test_unsupported_cyclone_model_fails_before_request(model, function, args):
    with patch.object(api, 'make_api_request') as request, pytest.raises(ValueError, match='wm-6'):
        function(*args, model=model)
    request.assert_not_called()


def test_conditions_other_model_is_not_silently_changed():
    response = {'forecasts': []}
    with patch.object(api, 'make_api_request', return_value=response) as request:
        assert api.get_point_forecast_conditions('37,-122', model='gfs') is response
    request.assert_called_once_with(
        api.FORECASTS_API_BASE_URL + '/gfs/point_forecast/conditions',
        params={'coordinates': '37,-122'},
    )
