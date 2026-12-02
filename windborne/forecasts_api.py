import json
import warnings
from pathlib import Path
from urllib.parse import quote

import requests

from .utils import (
    parse_time,
    parse_time_utc,
    save_arbitrary_response,
    print_table
)

from .api_request import make_api_request, API_BASE_URL
from .track_formatting import save_track

FORECASTS_API_BASE_URL = f"{API_BASE_URL}/forecasts/v1"
MODELS_API_BASE_URL = f"{API_BASE_URL}/models/v1"
WEATHER_API_BASE_URL = f"{API_BASE_URL}/weather/v1"
TCS_SUPPORTED_FORMATS = ('.csv', '.json', '.geojson', '.gpx', '.kml', '.little_r')


def _model_slug(model):
    # Most API routes still serve the retired WeatherMesh 4 under the bare "wm"
    # slug, so treat "wm" as the current WeatherMesh model.
    return 'wm-6' if model == 'wm' else model


# Run information
def get_run_information(initialization_time=None, ens_member=None, print_response=False, model='wm-6', domain=None):
    """
    Get run information for a given model initialization.

    Args:
        initialization_time (str, optional): Initialization time (ISO 8601). If omitted, latest is used.
        ens_member (str|int, optional): Ensemble member, for ensemble models
        print_response (bool, optional): Whether to print a formatted summary
        model (str, optional): Forecast model (e.g., wm-6, wm-6-3km)
        domain (str, optional): Regional domain for wm-6-3km (conus)

    Returns:
        dict: API response containing initialization_time, forecast_zero, in_progress, and available list
    """

    params = {}
    if initialization_time:
        params['initialization_time'] = parse_time(initialization_time, init_time_flag=True)
    if ens_member is not None:
        params['ens_member'] = ens_member

    if domain is not None:
        params['domain'] = domain

    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/run_information", params=params)

    if print_response and response is not None:
        print("Initialization time:", response.get('initialization_time'))
        print("Forecast zero:", response.get('forecast_zero'))
        in_progress = response.get('in_progress')
        if in_progress is not None:
            print("In progress:", in_progress)

        print("Available forecast hours:")
        available = response.get('available', [])
        for item in available:
            hour = item.get('forecast_hour')
            created_at = item.get('created_at')
            archived = item.get('archived')

            # eg:
            # - 0 (created at 2025-10-29T00:00:00.000Z, archived)
            # - 0 (created at 2025-10-29T00:00:00.000Z)
            # - 0 (archived)

            if created_at and archived:
                print(f" - {hour} (created at {created_at}, archived)")
            elif created_at and not archived:
                print(f" - {hour} (created at {created_at})")
            elif archived:
                print(f" - {hour} (archived)")
            else:
                print(f" - {hour}")

    return response


# Variables
def get_variables(print_response=False, model='wm-6'):
    """
    Get available variables and levels for a given model.

    Args:
        print_response (bool, optional): Whether to print a formatted summary
        model (str, optional): Forecast model (e.g., wm-6, wm-6-3km, mm)

    Returns:
        dict: Complete API catalog, including native and derived variables,
              levels, and available distribution selections.
    """

    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/variables")

    if print_response and response is not None:
        sfc = response.get('sfc_variables', [])
        upper = response.get('upper_variables', [])
        levels = response.get('levels', [])

        print("Surface variables:")
        for v in sfc:
            print(f" - {v}")

        if len(upper) > 0:
            print("Upper variables:")
            for v in upper:
                print(f" - {v}")
        else:
            print("No upper variables available")

        if len(levels) > 0:
            print("Levels:")
            for lvl in levels:
                print(f" - {lvl}")
        else:
            print("No levels available")

        for field, title in (
            ('derived_sfc_variables', 'Derived surface variables:'),
            ('derived_upper_variables', 'Derived upper variables:'),
        ):
            variables = response.get(field, [])
            if not variables:
                continue
            print(title)
            for variable in variables:
                print(f" - {variable}")

        if response.get('distribution_details'):
            print('Distribution details:')
            print(json.dumps(response['distribution_details'], indent=2))

    return response

def _format_point_forecast_coordinates(coordinates):
    if coordinates is None:
        return None

    if isinstance(coordinates, str):
        formatted_coordinates = coordinates
    elif isinstance(coordinates, list):
        coordinate_items = []
        for coordinate in coordinates:
            if isinstance(coordinate, tuple) or isinstance(coordinate, list):
                if len(coordinate) != 2:
                    print("Coordinates should be tuples or lists with two elements: latitude and longitude.")
                    return None

                coordinate_items.append(f"{coordinate[0]},{coordinate[1]}")
            elif isinstance(coordinate, str):
                coordinate_items.append(coordinate)
            elif isinstance(coordinate, dict):
                if 'latitude' in coordinate and 'longitude' in coordinate:
                    coordinate_items.append(f"{coordinate['latitude']},{coordinate['longitude']}")
                elif 'lat' in coordinate and 'lon' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['lon']}")
                elif 'lat' in coordinate and 'long' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['long']}")
                elif 'lat' in coordinate and 'lng' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['lng']}")
                else:
                    print("Coordinates should be dictionaries with keys 'latitude' and 'longitude'.")
                    return None
            else:
                print("Each coordinate must be a pair, a coordinate string, or a coordinate dictionary.")
                return None

        formatted_coordinates = ";".join(coordinate_items)
    else:
        print("Coordinates should be a string like '37,-121' or a list of coordinate entries.")
        return None

    formatted_coordinates = formatted_coordinates.replace(" ", "")
    return formatted_coordinates or None


def _format_point_forecast_stations(stations):
    if stations is None:
        return None

    if isinstance(stations, str):
        formatted_stations = stations
    elif isinstance(stations, list):
        station_items = []
        for station in stations:
            if not isinstance(station, str):
                print("Stations should be strings like 'PANC' or 'KJFK'.")
                return None
            station_items.append(station)
        formatted_stations = ";".join(station_items)
    else:
        print("Stations should be a string like 'PANC;KJFK' or a list of station IDs.")
        return None

    formatted_stations = formatted_stations.replace(" ", "").upper()
    return formatted_stations or None


def _looks_like_station_query(query):
    if isinstance(query, str):
        cleaned = query.strip()
        return cleaned != "" and "," not in cleaned and any(ch.isalpha() for ch in cleaned)

    if isinstance(query, list):
        if len(query) == 0:
            return False
        return all(
            isinstance(item, str)
            and item.strip() != ""
            and "," not in item
            and any(ch.isalpha() for ch in item)
            for item in query
        )

    return False


# Point forecasts
def get_point_forecasts(coordinates=None, min_forecast_time=None, max_forecast_time=None, min_forecast_hour=None, max_forecast_hour=None, initialization_time=None, output_file=None, print_response=False, model='mm', stations=None):
    """
    Get point forecasts from the API.

    Args:
        coordinates (str, list, optional): Coordinates in the format "latitude,longitude"
                                           or a list of tuples, lists, or dictionaries with keys 'latitude' and 'longitude'
        stations (str, list, optional): ICAO station IDs as a semicolon-delimited string
                                        (e.g. "PANC;KJFK") or a list of station IDs
        min_forecast_time (str, optional): Minimum forecast time in ISO 8601 format (YYYY-MM-DDTHH:00:00)
        max_forecast_time (str, optional): Maximum forecast time in ISO 8601 format (YYYY-MM-DDTHH:00:00)
        min_forecast_hour (int, optional): Minimum forecast hour
        max_forecast_hour (int, optional): Maximum forecast hour
        initialization_time (str, optional): Initialization time in ISO 8601 format (YYYY-MM-DDTHH:00:00)
        output_file (str, optional): Path to save the response data
                                      Supported formats: .json, .csv
        print_response (bool, optional): Whether to print the response data
        model (str, optional): mm (MetaMesh, the default)
    """

    raw_coordinates = coordinates
    raw_stations = stations

    # Preserve the existing CLI shape where the first positional argument may
    # be a semicolon-delimited station list instead of coordinates.
    if raw_stations is None and _looks_like_station_query(raw_coordinates):
        raw_stations = raw_coordinates
        raw_coordinates = None

    formatted_coordinates = _format_point_forecast_coordinates(raw_coordinates)
    if raw_coordinates is not None and formatted_coordinates is None:
        return

    formatted_stations = _format_point_forecast_stations(raw_stations)
    if raw_stations is not None and formatted_stations is None:
        return

    if not formatted_coordinates and not formatted_stations:
        print("To get point forecasts you must provide coordinates or stations.")
        return

    params = {}
    if formatted_coordinates:
        params["coordinates"] = formatted_coordinates
    if formatted_stations:
        params["stations"] = formatted_stations

    if min_forecast_time:
        params["min_forecast_time"] = parse_time(min_forecast_time)
    if max_forecast_time:
        params["max_forecast_time"] = parse_time(max_forecast_time)
    if min_forecast_hour is not None:
        params["min_forecast_hour"] = int(min_forecast_hour)
    if max_forecast_hour is not None:
        params["max_forecast_hour"] = int(max_forecast_hour)
    if initialization_time:
        initialization_time = parse_time(initialization_time,init_time_flag=True)
        params["initialization_time"] = initialization_time

    if print_response:
        print("Generating point forecast...")

    url = f"{FORECASTS_API_BASE_URL}/{model}/point_forecast"
    if model in ('wm', 'mm', 'metamesh'):
        url = f"{WEATHER_API_BASE_URL}/point"
    response = make_api_request(url, params=params)

    if output_file:
        save_arbitrary_response(output_file, response, csv_data_key='forecasts')

    if print_response:
        query_labels = []
        if formatted_coordinates:
            query_labels.extend(("coordinate", coordinate) for coordinate in formatted_coordinates.split(';'))
        if formatted_stations:
            query_labels.extend(("station", station_id) for station_id in formatted_stations.split(';'))

        keys = ['time', 'temperature_2m', 'dewpoint_2m', 'wind_u_10m', 'wind_v_10m', 'precipitation', 'pressure_msl']
        headers = ['Time', '2m Temperature (°C)', '2m Dewpoint (°C)', 'Wind U (m/s)', 'Wind V (m/s)', 'Precipitation (mm)', 'MSL Pressure (hPa)']

        for i in range(len(response['forecasts'])):
            query_kind, query_value = query_labels[i]
            if query_kind == "coordinate":
                latitude, longitude = query_value.split(',')
                print(f"\nForecast for ({latitude}, {longitude})")
            else:
                print(f"\nForecast for station {query_value}")
            print_table(response['forecasts'][i], keys=keys, headers=headers)

    return response


def _gridded_format_for_output(output_file):
    # .nc selects NetCDF; any other name gets Zarr.
    return 'netcdf' if str(output_file).lower().endswith('.nc') else 'zarr'


def _format_bbox(bbox):
    if bbox is None or isinstance(bbox, str):
        return bbox
    if len(bbox) != 4:
        raise ValueError('bbox must contain west, south, east and north.')
    return ','.join(str(value) for value in bbox)


def get_gridded_forecast(variable, time=None, initialization_time=None, forecast_hour=None, output_file=None, silent=False, ens_member=None, model='wm-6', level=None, include_distribution=False, include_members=False, format=None, domain=None, as_url=None, include_deterministic=None, skip_mean=None, bbox=None):
    """
    Get gridded forecast data from the API.
    Note that this is primarily meant to be used internally by the other functions in this module.

    Args:
        time (str, optional): Date in either ISO 8601 format (YYYY-MM-DDTHH:00:00)
                    or compact format (YYYYMMDDHH). May be used instead of initialization_time and forecast_hour.
        initialization_time (str, optional): Date in either ISO 8601 format (YYYY-MM-DDTHH:00:00)
                    or compact format (YYYYMMDDHH). May be used in conjunction with forecast_hour instead of time.
        forecast_hour (int, optional): The forecast hour to get the forecast for. May be used in conjunction with initialization_time instead of time.
        variable (str): The variable you want the forecast for
        level (int, optional): Pressure level in hPa for an upper-level variable
        output_file (str, optional): Path to save the response data. Without format,
                    .nc requests NetCDF and any other name requests Zarr; a name without
                    an extension gets .nc or .zarr.zip to match.
        include_distribution (bool, optional): Include percentiles, standard deviation, and thresholds when available (WM6 only)
        include_members (bool, optional): Include all ensemble members when available (WM6 only)
        format (str, optional): netcdf or zarr; omitted follows output_file (see above), or
                    the model's server default when there is no output_file
        domain (str, optional): Regional domain for wm-6-3km (conus)
        as_url (bool, optional): Return JSON with a download URL instead of the file.
                    output_file must be .json in this mode; no forecast data is
                    downloaded. Omitted/false keeps binary download behavior.
        bbox (str | list, optional): Region to crop to, as "west,south,east,north" in
                    degrees or a [west, south, east, north] list. Cannot be combined with as_url.
        include_deterministic (bool, optional): Include the WM6 deterministic forecast
        skip_mean (bool, optional): Omit the ensemble mean from WM6 output

    Returns:
        dict for as_url=True; otherwise a requests.Response containing forecast data.
        URL metadata may contain byte-range and inline parts for a WM6 subset; callers
        must interpret that manifest rather than treating its URL as a filtered file.
    """

    for name, value in (('as_url', as_url), ('include_deterministic', include_deterministic), ('skip_mean', skip_mean)):
        if value is not None and not isinstance(value, bool):
            raise ValueError(f'{name} must be a boolean or None.')
    metadata_path = Path(output_file) if as_url and output_file is not None else None
    if metadata_path is not None and metadata_path.suffix.lower() != '.json':
        raise ValueError('as_url=True saves URL metadata; output_file must use .json.')

    # backwards compatibility for time and variable order swap
    if time in ['temperature_2m', 'dewpoint_2m', 'wind_u_10m', 'wind_v_10m', '500/wind_u', '500/wind_v', '500/temperature', '850/temperature', 'pressure_msl', '500/geopotential', '850/geopotential', 'FULL']:
        variable, time = time, variable

    # require either time or initialization_time and forecast_hour
    if time is None and (initialization_time is None or forecast_hour is None):
        print("Error: you must provide either time or initialization_time and forecast_hour.")
        return
    elif time is not None and initialization_time is not None and forecast_hour is not None:
        print("Warning: time, initialization_time, forecast_hour all provided; using initialization_time and forecast_hour.")

    params = {}
    if initialization_time is not None and forecast_hour is not None:
        params["initialization_time"] = parse_time(initialization_time, init_time_flag=True)
        params["forecast_hour"] = forecast_hour
    elif time:
        params["time"] = parse_time(time)

    if ens_member is not None:
        params["ens_member"] = ens_member

    # Map variable strings like "500/temperature" to query params variable=temperature, level=500
    request_params = dict(params)
    if '/' in variable and variable.split('/')[0].isdigit():
        level_str, var_name = variable.split('/', 1)
        request_params['variable'] = var_name
        request_params['level'] = int(level_str)
    else:
        request_params['variable'] = variable

    if level is not None:
        request_params['level'] = level
    if include_distribution:
        request_params['include_distribution'] = 'true'
    if include_members:
        request_params['include_members'] = 'true'

    if format is None and output_file is not None and not as_url:
        format = _gridded_format_for_output(output_file)
    if format is not None:
        request_params["format"] = format
    if domain is not None:
        request_params["domain"] = domain
    if bbox is not None:
        request_params["bbox"] = _format_bbox(bbox)

    for name, value in (('as_url', as_url), ('include_deterministic', include_deterministic), ('skip_mean', skip_mean)):
        if value is not None:
            request_params[name] = str(value).lower()

    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/gridded", params=request_params, as_json=as_url is True)

    if response is None:
        return None

    if as_url:
        if metadata_path is not None:
            metadata_path.parent.mkdir(parents=True, exist_ok=True)
            with metadata_path.open('w', encoding='utf-8') as file:
                json.dump(response, file, indent=2)
            if not silent:
                print(f"URL metadata saved to {metadata_path}")
        return response

    if output_file:
        if not silent:
            print(f"Output URL found; downloading to {output_file}...")
        default_extension = '.nc' if format == 'netcdf' else '.zarr.zip'
        download_and_save_output(output_file, response, silent=silent, default_extension=default_extension)

    return response

def get_full_gridded_forecast(time=None, initialization_time=None, forecast_hour=None, output_file=None, silent=False, ens_member=None, model='wm-6', include_distribution=False, include_members=False, format=None, domain=None, as_url=None, include_deterministic=None, skip_mean=None, bbox=None):
    """
    Get gridded forecast data for all variables from the API.

    Args:
        time (str, optional): Date in either ISO 8601 format (YYYY-MM-DDTHH:00:00)
                    or compact format (YYYYMMDDHH). May be used instead of initialization_time and forecast_hour.
        initialization_time (str, optional): Date in either ISO 8601 format (YYYY-MM-DDTHH:00:00)
                    or compact format (YYYYMMDDHH). May be used in conjunction with forecast_hour instead of time.
        forecast_hour (int, optional): The forecast hour to get the forecast for. May be used in conjunction with initialization_time instead of time.
        output_file (str, optional): Path to save the response data. Without format,
                    .nc requests NetCDF and any other name requests Zarr.
        silent (bool, optional): Whether to print output
        ens_member (int, optional): The ensemble member to get the forecast for, for ensemble models
        model (str, optional): The model to get the forecast for (default wm-6)
        include_distribution (bool, optional): Include percentiles, standard deviation, and thresholds when available (WM6 only)
        include_members (bool, optional): Include all ensemble members when available (WM6 only)
        format (str, optional): netcdf or zarr; omitted follows output_file (see above), or
                    the model's server default when there is no output_file
        domain (str, optional): Regional domain for wm-6-3km (conus)
        as_url (bool, optional): Return JSON with a download URL instead of the file.
                    output_file must be .json in this mode; no forecast data is
                    downloaded. Omitted/false keeps binary download behavior.
        bbox (str | list, optional): Region to crop to, as "west,south,east,north" in
                    degrees or a [west, south, east, north] list. Cannot be combined with as_url.
        include_deterministic (bool, optional): Include the WM6 deterministic forecast
        skip_mean (bool, optional): Omit the ensemble mean from WM6 output

    Returns:
        dict for as_url=True; otherwise a requests.Response containing forecast data.
        URL metadata may contain byte-range and inline parts for a WM6 subset; callers
        must interpret that manifest rather than treating its URL as a filtered file.
    """

    return get_gridded_forecast(variable="all", time=time, initialization_time=initialization_time, forecast_hour=forecast_hour, output_file=output_file, silent=silent, ens_member=ens_member, model=model, include_distribution=include_distribution, include_members=include_members, format=format, domain=domain, as_url=as_url, include_deterministic=include_deterministic, skip_mean=skip_mean, bbox=bbox)


def _tropical_cyclone_basin(basin, legacy=False):
    if basin is None:
        return None
    basin = basin.upper()
    if legacy:
        if basin == 'AL':
            basin = 'NA'
        supported = ('NA', 'EP', 'WP', 'NI', 'SI', 'AU', 'SP')
    else:
        if basin == 'NA':
            basin = 'AL'
        supported = ('AL', 'EP', 'CP', 'WP', 'NI', 'SI', 'AU', 'SP')
    if basin not in supported:
        raise ValueError(f'basin must be one of {", ".join(supported)}')
    return basin


def _tropical_cyclone_tracks(response):
    """Adapt current envelopes and legacy ID-to-track maps to file exporters."""
    is_list_response = 'tropical_cyclones' in response
    if is_list_response:
        cyclones = response['tropical_cyclones']
    elif 'tropical_cyclone_id' in response:
        cyclones = {response['tropical_cyclone_id']: response}
    else:
        cyclones = response
    tracks = {}
    empty_paths = []
    for cyclone_id, cyclone in cyclones.items():
        # A listed cyclone can legitimately have no predicted track. Only an
        # explicit empty list has this meaning; absent detail is still an error.
        if is_list_response and isinstance(cyclone, dict) and cyclone.get('path') == []:
            empty_paths.append(cyclone_id)
            continue
        path = cyclone if isinstance(cyclone, list) else cyclone.get('path') or cyclone.get('mean_path')
        if path:
            paths = [(cyclone_id, path)]
        else:
            members = cyclone.get('members_path', []) if isinstance(cyclone, dict) else []
            members = [member for member in members if member.get('path')]
            if not members:
                raise ValueError(f'No track points available for {cyclone_id}; request include_members=True for unmatched cyclones.')
            # Unmatched cyclones have one member path. Keep that cyclone's ID;
            # if multiple members are returned, identify each as a separate track.
            paths = [
                (cyclone_id if len(members) == 1 else f'{cyclone_id}/member/{member["member"]}', member['path'])
                for member in members
            ]
        for track_id, path in paths:
            tracks[track_id] = [dict(point, time=point.get('valid_at', point.get('time'))) for point in path]
    if empty_paths:
        if not tracks:
            raise ValueError('No track points available: all returned cyclones have empty paths.')
        warnings.warn(
            f'Skipping cyclones with empty paths in track export: {", ".join(empty_paths)}. '
            'The complete JSON response is unchanged.',
            UserWarning,
            stacklevel=3,
        )
    return tracks


def _save_tropical_cyclone_response(output_file, response, format):
    if format == 'deck':
        with open(output_file, 'wb') as f:
            f.write(response.content)
    elif output_file.lower().endswith('.json') or (format == 'geojson' and output_file.lower().endswith('.geojson')):
        # Preserve the API's envelope, metadata, cones and landfalls.
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(response, f, indent=4)
    elif format == 'geojson':
        raise ValueError('Save a GeoJSON response to a .json or .geojson file.')
    else:
        if not output_file.lower().endswith(TCS_SUPPORTED_FORMATS):
            raise ValueError('Unsupported tropical cyclone file format.')
        save_track(output_file, _tropical_cyclone_tracks(response), require_ids=True)


def _print_tropical_cyclone_response(response):
    if response.get('type') == 'FeatureCollection':
        print(json.dumps(response, indent=2))
        return
    if 'initialization_time' in response:
        print('Tropical Cyclones for initialization time:', response['initialization_time'])
    if 'tropical_cyclones' in response:
        cyclones = response['tropical_cyclones']
    elif 'tropical_cyclone_id' in response:
        cyclones = {response['tropical_cyclone_id']: response}
    else:
        cyclones = response
    if not cyclones:
        print('No tropical cyclones for this request.')
    for cyclone_id, cyclone in cyclones.items():
        print(f'\nCyclone ID: {cyclone_id}')
        if isinstance(cyclone, list):
            print_table(cyclone, keys=['time', 'latitude', 'longitude'], headers=['Time', 'Latitude', 'Longitude'])
        else:
            print_table([cyclone], keys=['storm_name', 'start_time', 'end_time', 'max_wind_kt', 'min_mslp_hpa'],
                        headers=['Storm', 'Start', 'End', 'Max wind (kt)', 'Min pressure (hPa)'])
            path = cyclone.get('path', cyclone.get('mean_path', []))
            if path:
                print_table(path, keys=['valid_at', 'latitude', 'longitude'], headers=['Time', 'Latitude', 'Longitude'])


def get_tropical_cyclones(initialization_time=None, basin=None, output_file=None, print_response=False, model='wm-6', include_details=False, include_unofficial_ids=False, format='json'):
    """Get the published cyclone summary or detailed tracks for a model run.

    model defaults to 'wm-6', the current tracker. initialization_time defaults
    to the latest published run. basin accepts AL, EP, CP, WP, NI, SI, AU, SP, and the
    legacy alias NA for AL. For wm-6, include_details adds paths, landfalls and
    cones; include_unofficial_ids includes unmatched member tracks. format is
    json or geojson. Existing positional arguments retain their order.

    Explicit model='gfs' or model='ecmwf-det' selects legacy tracks, returned as
    an ID-to-track dictionary with time, latitude and longitude. These routes
    ignore include_details and include_unofficial_ids, use NA for the Atlantic
    instead of AL, and do not support CP.

    format selects the API response and return value. JSON files retain the
    full response. With format='json', a .geojson file contains locally
    converted tracks while the return value stays JSON. Use format='geojson'
    to return and save native GeoJSON, including its additional features and
    metadata. Track exports, including .geojson, request details automatically.
    Cyclones with explicit empty paths are omitted from track exports with a
    warning; if every returned cyclone has an empty path, export raises an
    error without overwriting the output file. JSON retains all cyclones.
    """
    if format not in ('json', 'geojson'):
        raise ValueError('format must be json or geojson')
    if output_file and output_file.lower().endswith('.geojson'):
        include_details = True
    if output_file and not output_file.lower().endswith(('.json', '.geojson')):
        if format == 'geojson':
            raise ValueError('Save a GeoJSON response to a .json or .geojson file.')
        include_details = True
    params = {
        'include_details': str(include_details).lower(),
        'include_unofficial_ids': str(include_unofficial_ids).lower(),
        'format': format,
    }
    if initialization_time is not None and initialization_time != 'latest':
        params['initialization_time'] = parse_time(initialization_time, init_time_flag=True)
    # Only this exact route uses the new tracker; aliases and other models
    # still go through the legacy /tcs service in the API gateway.
    legacy = model != 'wm-6'
    if basin is not None:
        params['basin'] = _tropical_cyclone_basin(basin, legacy=legacy)
    suffix = '.geojson' if legacy and format == 'geojson' else ''
    url = f'{FORECASTS_API_BASE_URL}/{model}/tropical_cyclones{suffix}'
    if not legacy:
        url = f'{WEATHER_API_BASE_URL}/events/tropical_cyclones'
    response = make_api_request(url, params=params)
    if response is None:
        return None
    if output_file:
        _save_tropical_cyclone_response(output_file, response, format)
    if print_response:
        _print_tropical_cyclone_response(response)
    return response


def get_tropical_cyclone(tropical_cyclone_id, initialization_time=None, include_members=False, include_cones=False, format='json', model='wm-6', output_file=None, print_response=False):
    """Get one cyclone's detail, optional member paths/cones, GeoJSON or A-deck.

    Returns a dict for json/geojson, or a requests.Response for deck. Omitted
    initialization_time selects the latest published run containing this storm.
    format selects the API response and return value. With format='json', a
    .geojson file contains locally converted tracks while the return value
    stays JSON. Use format='geojson' to return and save native GeoJSON intact.
    Local GeoJSON, CSV, GPX, KML and little_r exports request member paths so
    unmatched cyclones can be exported; matched cyclones export their mean path.
    """
    if format not in ('json', 'geojson', 'deck'):
        raise ValueError('format must be json, geojson, or deck')
    if output_file and format == 'json' and output_file.lower().endswith(('.geojson', '.csv', '.gpx', '.kml', '.little_r')):
        include_members = True
    params = {
        'include_members': str(include_members).lower(),
        'include_cones': str(include_cones).lower(),
        'format': format,
    }
    if initialization_time is not None and initialization_time != 'latest':
        params['initialization_time'] = parse_time(initialization_time, init_time_flag=True)
    tc_id = quote(tropical_cyclone_id, safe='')
    url = f'{FORECASTS_API_BASE_URL}/{model}/tropical_cyclones/{tc_id}'
    if model == 'wm-6':
        url = f'{WEATHER_API_BASE_URL}/events/tropical_cyclones/{tc_id}'
    response = make_api_request(url, params=params, as_json=format != 'deck')
    if response is None:
        return None
    if output_file:
        _save_tropical_cyclone_response(output_file, response, format)
    if print_response:
        if format == 'deck':
            print(response.text)
        else:
            _print_tropical_cyclone_response(response)
    return response


def get_tropical_cyclone_index(basin=None, include_unofficial_ids=False, min_time=None, max_time=None, page=None, page_size=None, model='wm-6', output_file=None, print_response=False):
    """Get one page of published cyclones whose lifetimes overlap the time bounds.

    page defaults to 0 and page_size to 64 on the server (maximum 500).
    An empty CSV page reports no data and leaves the output file untouched;
    the complete pagination response is still returned.
    """
    params = {'include_unofficial_ids': str(include_unofficial_ids).lower()}
    if basin is not None:
        params['basin'] = _tropical_cyclone_basin(basin)
    for name, value in [('min_time', min_time), ('max_time', max_time)]:
        if value is not None:
            params[name] = parse_time(value)
    for name, value in [('page', page), ('page_size', page_size)]:
        if value is not None:
            params[name] = value
    url = f'{FORECASTS_API_BASE_URL}/{model}/tropical_cyclones/index'
    if model == 'wm-6':
        url = f'{WEATHER_API_BASE_URL}/events/tropical_cyclones/index'
    response = make_api_request(url, params=params)
    if response is None:
        return None
    cyclones = response.get('tropical_cyclones', {})
    if isinstance(cyclones, dict):
        cyclones = list(cyclones.values())
    if output_file:
        if output_file.lower().endswith('.csv'):
            save_arbitrary_response(output_file, {'tropical_cyclones': cyclones}, csv_data_key='tropical_cyclones')
        else:
            save_arbitrary_response(output_file, response)
    if print_response:
        print_table(cyclones, keys=['tropical_cyclone_id', 'storm_name', 'start_time', 'end_time'],
                    headers=['Cyclone ID', 'Storm', 'Start', 'End'])
    return response


def get_tropical_cyclone_init_times(tropical_cyclone_id, model='wm-6', print_response=False):
    """Get published initialization times containing this cyclone."""
    tc_id = quote(tropical_cyclone_id, safe='')
    url = f'{FORECASTS_API_BASE_URL}/{model}/tropical_cyclones/{tc_id}/init_times'
    if model == 'wm-6':
        url = f'{WEATHER_API_BASE_URL}/events/tropical_cyclones/{tc_id}/initialization_times'
    response = make_api_request(url)
    if print_response and response is not None:
        print('Latest initialization time:', response.get('latest'))
        print('Available initialization times:')
        for time in response.get('available', []):
            print(f' - {time}')
    return response


def get_calculation_times_tropical_cyclones(print_response=False, model='wm-6'):
    """Get completed, in-progress and incomplete tropical cyclone calculations."""
    response = make_api_request(f'{MODELS_API_BASE_URL}/{model}/calculation_times/tropical_cyclones')
    if print_response and response is not None:
        print('Latest calculation time:', response.get('latest'))
        for key in ('available', 'in_progress', 'incomplete'):
            print(f'{key.replace("_", " ").capitalize()} calculation times:')
            for time in response.get(key, []):
                print(f' - {time}')
    return response


def get_point_forecast_conditions(coordinates, hourly_interval=None, model='wm-6', output_file=None, print_response=False, include_sky_state_icon=False,
                                  min_forecast_time=None, max_forecast_time=None):
    """Get hourly, daily and day/night conditions for up to ten locations.

    coordinates accepts a semicolon-separated string or a list of coordinate
    pairs/dictionaries. hourly_interval defaults to 1 on the server; supported
    intervals are 1, 2, 3, 4, 6 and 8 hours.
    include_sky_state_icon adds sky_state_icon_url and sky_state_condition to
    each block when True; it defaults to False.
    min_forecast_time and max_forecast_time limit the response to the blocks
    that contain a time in that inclusive range; blocks are returned whole.
    Times accept ISO 8601 or YYYYMMDDHH; inputs without a timezone are UTC.
    Omit both for the full forecast horizon.
    output_file must use .json to preserve the full response, including its
    nested hourly, daily, and day_night arrays and metadata.
    """
    output_path = Path(output_file) if output_file is not None else None
    if output_path is not None and output_path.suffix.lower() != '.json':
        raise ValueError('Conditions output files must use .json to preserve all forecast periods.')
    coordinates = _format_point_forecast_coordinates(coordinates)
    if not coordinates:
        print('To get forecast conditions you must provide coordinates.')
        return None
    params = {'coordinates': coordinates}
    if hourly_interval is not None:
        params['hourly_interval'] = hourly_interval
    if include_sky_state_icon:
        params['include_sky_state_icon'] = 'true'
    for name, value in (('min_forecast_time', min_forecast_time), ('max_forecast_time', max_forecast_time)):
        if value is not None:
            params[name] = parse_time_utc(value)
    url = f'{FORECASTS_API_BASE_URL}/{model}/point_forecast/conditions'
    if model in ('wm-6', 'mm', 'metamesh'):
        url = f'{MODELS_API_BASE_URL}/{model}/point_forecast/conditions'
    response = make_api_request(url, params=params)
    if output_path is not None and response is not None:
        save_arbitrary_response(str(output_path), response)
    if print_response and response is not None:
        for forecast in response.get('forecasts', []):
            print(f'\nForecast for ({forecast["latitude"]}, {forecast["longitude"]})')
            for period in ('hourly', 'daily', 'day_night'):
                print(period.replace('_', ' ').capitalize())
                print_table(forecast.get(period, []), keys=['start_time', 'end_time', 'text'], headers=['Start', 'End', 'Conditions'])
    return response


def get_initialization_times(print_response=False, ens_member=None, model='wm-6', domain=None):
    """
    Get available WeatherMesh initialization times (also known as cycle times).

    Returns dict with keys "latest", "available", "in_progress", and "incomplete".
    domain selects the wm-6-3km regional domain (conus).
    """

    params = {
        'ens_member': ens_member,
    }
    if domain is not None:
        params['domain'] = domain

    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/initialization_times", params=params)

    if print_response and response is not None:
        print("Latest initialization time:", response.get('latest'))
        for key in ('available', 'in_progress', 'incomplete'):
            print(f'{key.replace("_", " ").capitalize()} initialization times:')
            for time in response.get(key, []):
                print(f" - {time}")

    return response


def get_archived_initialization_times(print_response=False, ens_member=None, model='wm-6', page_end=None, page=None, page_size=None, order=None, domain=None):
    """Get one page of archived runs for wm-6 or wm-6-3km.

    page is zero-indexed; page_size defaults to 64 on the server (maximum 500).
    order accepts "newest" (the server default) or "oldest". page_end, kept for
    compatibility, lists only runs at or before that time.
    """
    params = {}
    if ens_member is not None:
        params['ens_member'] = ens_member
    if page_end is not None:
        params['page_end'] = parse_time(page_end)
    for name, value in [('page', page), ('page_size', page_size), ('order', order), ('domain', domain)]:
        if value is not None:
            params[name] = value
    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/initialization_times/archive", params=params)

    if print_response and response is not None:
        print("Available archived initialization times:")
        times = response.get('archived_initialization_times', []) if isinstance(response, dict) else response
        for time in times:
            print(f" - {time}")
        if isinstance(response, dict) and 'total' in response:
            print(f"Page {response.get('page')} (page size {response.get('page_size')}) of {response['total']} archived initialization times")

    return response


# Tropical cyclones
def print_tc_supported_formats():
    """Print supported file formats for saving tcs data."""
    print("Supported formats:")
    for fmt in TCS_SUPPORTED_FORMATS:
        print(f"  - {fmt}")


def download_and_save_output(output_file, response, silent=False, default_extension='.nc'):
    """
    Downloads a forecast output from a presigned S3 url contained in a response and saves it to a file.

    Args:
        output_file (str): Path where to save the output file
        response (str): Response that contains the S3 url to download the data from
        default_extension (str): Extension to add when output_file has no extension

    Returns:
        bool: True if successful, False otherwise
    """

    # Add default extension if no extension is present
    if '.' not in output_file.split('/')[-1]:
        output_file = output_file + default_extension

    try:
        # Save the content directly to file
        with open(output_file, 'wb') as f:
            f.write(response.content)

        if not silent:
            print(f"Data Successfully saved to {output_file}")

        return True

    except requests.exceptions.RequestException as e:
        if not silent:
            print(f"Error downloading the file: {e}")
        return False
    except Exception as e:
        if not silent:
            print(f"Error processing the file: {e}")
        return False

def get_population_weighted_hdds(initialization_time=None, ens_member=None, output_file=None, print_response=False, model='wm-6'):
    """
    Get forecasted population-weighted HDDs from the API.
    Omitted initialization_time selects the latest calculated degree-day run.
    output_file supports .json or a region-by-date .csv table.
    ens_member is ignored by the API and kept only for compatibility.
    """
    params = {}
    if initialization_time is not None and initialization_time != 'latest':
        params["initialization_time"] = parse_time(initialization_time, init_time_flag=True)
    if ens_member is not None:
        params["ens_member"] = ens_member
    response = make_api_request(f"{WEATHER_API_BASE_URL}/events/degree_days/{_model_slug(model)}/hdds", params=params, as_json=True)
    if response is None:
        return None

    if output_file:
        if output_file.lower().endswith('.csv'):
            import csv

            dates = response['dates']
            hdd_map = response.get('hdd', {})

            keys = list(hdd_map.keys())
            is_date_keyed = False
            if len(keys) > 0 and isinstance(keys[0], str):
                import re
                is_date_keyed = re.match(r"^\d{4}-\d{2}-\d{2}", keys[0]) is not None

            if is_date_keyed:
                region_set = set()
                for date in dates:
                    if isinstance(hdd_map.get(date), dict):
                        region_set.update(hdd_map[date].keys())
                regions = sorted(region_set)
                with open(output_file, 'w') as f:
                    writer = csv.writer(f)
                    writer.writerow(['Region'] + dates)
                    for region in regions:
                        row = [region]
                        for date in dates:
                            value = ''
                            if isinstance(hdd_map.get(date), dict):
                                value = hdd_map[date].get(region, '')
                            row.append(value)
                        writer.writerow(row)
            else:
                regions = sorted(hdd_map.keys())
                with open(output_file, 'w') as f:
                    writer = csv.writer(f)
                    writer.writerow(['Region'] + dates)
                    for region in regions:
                        writer.writerow([region] + [hdd_map.get(region, {}).get(date, '') for date in dates])
        else:
            save_arbitrary_response(output_file, response)

    if print_response:
        dates = response['dates']
        hdd_map = response.get('hdd', {})
        keys = list(hdd_map.keys())
        is_date_keyed = False
        if len(keys) > 0 and isinstance(keys[0], str):
            import re
            is_date_keyed = re.match(r"^\d{4}-\d{2}-\d{2}", keys[0]) is not None

        if is_date_keyed:
            region_set = set()
            for date in dates:
                if isinstance(hdd_map.get(date), dict):
                    region_set.update(hdd_map[date].keys())
            for region in sorted(region_set):
                print(f"{region}:")
                for date in dates:
                    if isinstance(hdd_map.get(date), dict) and region in hdd_map[date]:
                        print(f"  {date}: {hdd_map[date][region]}")
        else:
            for region in sorted(hdd_map.keys()):
                print(f"{region}:")
                for date in dates:
                    if isinstance(hdd_map.get(region), dict) and date in hdd_map[region]:
                        print(f"  {date}: {hdd_map[region][date]}")
    
    return response

def get_population_weighted_cdds(initialization_time=None, ens_member=None, output_file=None, print_response=False, model='wm-6'):
    """
    Get forecasted population-weighted CDDs from the API.
    Omitted initialization_time selects the latest calculated degree-day run.
    output_file supports .json or a region-by-date .csv table.
    ens_member is ignored by the API and kept only for compatibility.
    """
    params = {}
    if initialization_time is not None and initialization_time != 'latest':
        params["initialization_time"] = parse_time(initialization_time, init_time_flag=True)
    if ens_member is not None:
        params["ens_member"] = ens_member
    response = make_api_request(f"{WEATHER_API_BASE_URL}/events/degree_days/{_model_slug(model)}/cdds", params=params, as_json=True)
    if response is None:
        return None

    if output_file:
        if output_file.lower().endswith('.csv'):
            import csv

            dates = response['dates']
            cdd_map = response.get('cdd', {})

            keys = list(cdd_map.keys())
            is_date_keyed = False
            if len(keys) > 0 and isinstance(keys[0], str):
                import re
                is_date_keyed = re.match(r"^\d{4}-\d{2}-\d{2}", keys[0]) is not None

            if is_date_keyed:
                region_set = set()
                for date in dates:
                    if isinstance(cdd_map.get(date), dict):
                        region_set.update(cdd_map[date].keys())
                regions = sorted(region_set)
                with open(output_file, 'w') as f:
                    writer = csv.writer(f)
                    writer.writerow(['Region'] + dates)
                    for region in regions:
                        row = [region]
                        for date in dates:
                            value = ''
                            if isinstance(cdd_map.get(date), dict):
                                value = cdd_map[date].get(region, '')
                            row.append(value)
                        writer.writerow(row)
            else:
                regions = sorted(cdd_map.keys())
                with open(output_file, 'w') as f:
                    writer = csv.writer(f)
                    writer.writerow(['Region'] + dates)
                    for region in regions:
                        writer.writerow([region] + [cdd_map.get(region, {}).get(date, '') for date in dates])
        else:
            save_arbitrary_response(output_file, response)

    if print_response:
        dates = response['dates']
        cdd_map = response.get('cdd', {})
        keys = list(cdd_map.keys())
        is_date_keyed = False
        if len(keys) > 0 and isinstance(keys[0], str):
            import re
            is_date_keyed = re.match(r"^\d{4}-\d{2}-\d{2}", keys[0]) is not None

        if is_date_keyed:
            region_set = set()
            for date in dates:
                if isinstance(cdd_map.get(date), dict):
                    region_set.update(cdd_map[date].keys())
            for region in sorted(region_set):
                print(f"{region}:")
                for date in dates:
                    if isinstance(cdd_map.get(date), dict) and region in cdd_map[date]:
                        print(f"  {date}: {cdd_map[date][region]}")
        else:
            for region in sorted(cdd_map.keys()):
                print(f"{region}:")
                for date in dates:
                    if isinstance(cdd_map.get(region), dict) and date in cdd_map[region]:
                        print(f"  {date}: {cdd_map[region][date]}")
    
    return response


def get_analysis_available_times(source='ecmwf_det_anl', print_response=False):
    """
    Get available analysis times for a given source.

    Args:
        source (str): Analysis source (ecmwf_det_anl, ecmwf_ens_anl, era5)
        print_response (bool, optional): Whether to print formatted output

    Returns:
        dict: API response with available times, latest, and source
    """
    response = make_api_request(f"{FORECASTS_API_BASE_URL}/{source}/analysis/available_times")

    if print_response and response is not None:
        print("Source:", response.get('source'))
        print("Latest:", response.get('latest'))
        print("Available times:")
        for t in response.get('available', []):
            print(f" - {t}")

    return response


def get_analysis_variables(source='ecmwf_det_anl', print_response=False):
    """
    Get available variables for a given analysis source.

    Args:
        source (str): Analysis source (ecmwf_det_anl, ecmwf_ens_anl, era5)
        print_response (bool, optional): Whether to print formatted output

    Returns:
        dict: API response with analysis variables, levels
    """
    # The variables catalog uses model names, unlike the analysis data routes.
    model = {'ecmwf_det_anl': 'ifs_anl', 'ecmwf_ens_anl': 'ens_anl'}.get(source, source)
    response = make_api_request(f"{MODELS_API_BASE_URL}/{model}/variables")

    if print_response and response is not None:
        analysis = response.get('analysis', response)
        sfc = analysis.get('sfc_variables', [])
        upper = analysis.get('upper_variables', [])
        levels = analysis.get('levels', [])

        print("Surface variables:")
        for v in sfc:
            print(f" - {v}")

        if upper:
            print("Upper variables:")
            for v in upper:
                print(f" - {v}")

        if levels:
            print("Levels:")
            for lvl in levels:
                print(f" - {lvl}")

    return response


def get_interpolated_analysis(source='ecmwf_det_anl', coordinates=None, time=None, output_file=None, print_response=False):
    """
    Get analysis data interpolated to specific coordinates.

    Args:
        source (str): Analysis source (ecmwf_det_anl, ecmwf_ens_anl, era5)
        coordinates (str|list): Coordinates as "lat,lon;lat,lon" or list of tuples/dicts
        time (str): Time to retrieve data for (ISO 8601)
        output_file (str, optional): Path to save response (.json or .csv)
        print_response (bool, optional): Whether to print formatted output

    Returns:
        dict: API response with analysis data
    """
    if not coordinates:
        print("To get interpolated analysis you must provide coordinates.")
        return

    formatted_coordinates = coordinates
    if isinstance(coordinates, list):
        coordinate_items = []
        for coordinate in coordinates:
            if isinstance(coordinate, (tuple, list)):
                if len(coordinate) != 2:
                    print("Coordinates should be tuples or lists with two elements: latitude and longitude.")
                    return
                coordinate_items.append(f"{coordinate[0]},{coordinate[1]}")
            elif isinstance(coordinate, str):
                coordinate_items.append(coordinate)
            elif isinstance(coordinate, dict):
                if 'latitude' in coordinate and 'longitude' in coordinate:
                    coordinate_items.append(f"{coordinate['latitude']},{coordinate['longitude']}")
                elif 'lat' in coordinate and 'lon' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['lon']}")
                elif 'lat' in coordinate and 'long' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['long']}")
                elif 'lat' in coordinate and 'lng' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['lng']}")
                else:
                    print("Coordinates should be dictionaries with keys 'latitude' and 'longitude'.")
                    return
        formatted_coordinates = ";".join(coordinate_items)

    formatted_coordinates = formatted_coordinates.replace(" ", "")

    if not time:
        print("To get interpolated analysis you must provide a time.")
        return

    params = {
        "coordinates": formatted_coordinates,
        "time": parse_time(time),
    }

    response = make_api_request(f"{FORECASTS_API_BASE_URL}/{source}/analysis/interpolated", params=params)

    if output_file:
        save_arbitrary_response(output_file, response, csv_data_key='forecasts')

    if print_response and response is not None:
        print(f"Source: {response.get('source')}")
        print(f"Time: {response.get('time')}")

        analysis = response.get('forecasts', [])
        keys = ['time', 'temperature_2m', 'dewpoint_2m', 'wind_u_10m', 'wind_v_10m', 'precipitation', 'pressure_msl', 'latitude', 'longitude']
        headers = ['Time', '2m Temp (°C)', '2m Dewpoint (°C)', 'Wind U (m/s)', 'Wind V (m/s)', 'Precip (mm)', 'MSL Pressure (hPa)', 'Latitude', 'Longitude']

        for i, point_data in enumerate(analysis):
            if isinstance(point_data, list):
                print(f"\nPoint {i+1}:")
                print_table(point_data, keys=keys, headers=headers)
            elif isinstance(point_data, dict):
                print(f"\nPoint {i+1}:")
                print_table([point_data], keys=keys, headers=headers)

    return response


def get_gridded_analysis(source='ecmwf_det_anl', variable=None, time=None, output_file=None, output_format=None):
    """
    Get gridded analysis data for a variable.

    Args:
        source (str): Analysis source (ecmwf_det_anl, ecmwf_ens_anl, era5)
        variable (str): Variable to download (e.g., temperature_2m)
        time (str): Time to retrieve data for (ISO 8601)
        output_file (str): Path to save output file (.nc or .zarr)
        output_format (str, optional): Output format (zarr or netcdf)

    Returns:
        Response object or None
    """
    if not variable:
        print("To get gridded analysis you must provide a variable.")
        return
    if not time:
        print("To get gridded analysis you must provide a time.")
        return

    params = {
        "variable": variable,
        "time": parse_time(time),
    }
    if output_format:
        params["format"] = output_format

    response = make_api_request(f"{FORECASTS_API_BASE_URL}/{source}/analysis/gridded", params=params, as_json=False)

    if response is None:
        return None

    if output_file:
        if output_format == 'zarr' or output_file.endswith('.zarr'):
            with open(output_file, 'wb') as f:
                f.write(response.content)
            print(f"Data Successfully saved to {output_file}")
        else:
            download_and_save_output(output_file, response)

    return response


def get_calculation_times_degree_days(ens_member=None, print_response=False, model='wm-6'):
    """
    Get available calculation times for degree days forecasts.

    Returns dict with keys "available", "in_progress", "incomplete", and "latest".
    ens_member is ignored by the API and kept only for compatibility.
    """

    params = {}
    if ens_member is not None:
        params["ens_member"] = ens_member

    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/calculation_times/degree_days", params=params, as_json=True)

    if print_response and response is not None:
        print("Latest calculation time:", response.get('latest'))
        print("Available calculation times:")
        for time in response.get('available', []):
            print(f" - {time}")

        print("In progress calculation times:")
        for time in response.get('in_progress', []):
            print(f" - {time}")

        print("Incomplete calculation times:")
        for time in response.get('incomplete', []):
            print(f" - {time}")

    return response


# Station forecasts
def get_available_stations(output_file=None, print_response=False, model='mm'):
    """
    Get the list of ASOS weather stations with station-specific forecasts.

    Args:
        output_file (str, optional): Path to save the response data (.json or .csv)
        print_response (bool, optional): Whether to print a formatted table
        model (str, optional): mm (MetaMesh, the default). wm is an alias for mm;
                               metamesh returns the same stations in a wrapped object.

    Returns:
        list: Array of station objects with station_id, station_name, latitude, longitude
    """
    # MetaMesh serves station forecasts. The legacy wm list is stale, and the
    # metamesh route keeps its wrapped response shape.
    url = f"{FORECASTS_API_BASE_URL}/{model}/point_forecast/stations"
    if model in ('wm', 'mm'):
        url = f"{MODELS_API_BASE_URL}/mm/point_forecast/stations"
    response = make_api_request(url)

    if output_file:
        save_arbitrary_response(output_file, response)

    if print_response and response is not None:
        stations = response if isinstance(response, list) else response.get('stations', response)
        print(f"Available stations ({len(stations)}):\n")
        print_table(stations, keys=['station_id', 'station_name', 'latitude', 'longitude'],
                    headers=['Station ID', 'Station Name', 'Latitude', 'Longitude'])

    return response


def get_station_forecast(station_id, initialization_time=None, output_file=None, print_response=False, model='mm'):
    """
    Get the weather forecast for a specific ASOS station.

    Args:
        station_id (str): ICAO station identifier (e.g., PANC, KJFK, SFO)
        initialization_time (str, optional): Initialization time in ISO 8601 format (YYYY-MM-DDTHH:00:00).
                                              If omitted, latest is used.
        output_file (str, optional): Path to save the response data (.json or .csv)
        print_response (bool, optional): Whether to print a formatted table
        model (str, optional): mm (MetaMesh, the default). wm and metamesh are
                               accepted as aliases for mm.

    Returns:
        dict: Forecast data including station_id, latitude, longitude, model,
              initialization_time, forecast_zero, and forecast array
    """
    if not station_id:
        print("To get a station forecast you must provide a station_id.")
        return

    params = {}
    if initialization_time:
        params['initialization_time'] = parse_time(initialization_time, init_time_flag=True)

    if model in ('wm', 'mm', 'metamesh'):
        station_id = station_id.strip().upper()
        if not station_id or ';' in station_id or ',' in station_id:
            raise ValueError('Provide one station ID; use get_point_forecasts for multiple stations.')
        params['stations'] = station_id
        response = make_api_request(f"{WEATHER_API_BASE_URL}/point", params=params)
        if response is None:
            return None

        forecasts = response['forecasts']
        if len(forecasts) > 1:
            raise ValueError('Expected a forecast for exactly one station.')
        if not forecasts or not forecasts[0]:
            print(f"No point forecasts found for station {station_id}.")
            return None

        # Keep the single-station helper's existing envelope and all forecast fields.
        forecast = forecasts[0]
        response = dict(response)
        del response['forecasts']
        response.update(
            station_id=station_id, latitude=forecast[0]['latitude'], longitude=forecast[0]['longitude'],
            model='metamesh', forecast=forecast,
        )
    else:
        response = make_api_request(f"{FORECASTS_API_BASE_URL}/{model}/point_forecast/stations/{station_id}", params=params)

    if response is None:
        return None

    if output_file:
        save_arbitrary_response(output_file, response, csv_data_key='forecast')

    if print_response and response is not None:
        print(f"Station: {response.get('station_id')}")
        print(f"Location: ({response.get('latitude')}, {response.get('longitude')})")
        print(f"Model: {response.get('model')}")
        print(f"Initialization time: {response.get('initialization_time')}")
        print(f"Forecast zero: {response.get('forecast_zero')}\n")

        keys = ['time', 'temperature_2m', 'dewpoint_2m', 'wind_u_10m', 'wind_v_10m', 'precipitation', 'pressure_msl']
        headers = ['Time', '2m Temp (°C)', '2m Dewpoint (°C)', 'Wind U (m/s)', 'Wind V (m/s)', 'Precip (mm)', 'MSL Pressure (hPa)']
        print_table(response.get('forecast', []), keys=keys, headers=headers)

    return response


# Interpolated sounding
def get_interpolated_sounding(coordinates, time=None, initialization_time=None, forecast_hour=None, output_file=None, print_response=False, model='wm-6'):
    """
    Get an interpolated forecast sounding (vertical atmospheric profile) for a coordinate.

    Args:
        coordinates (str | tuple): Coordinates as "latitude,longitude" or a (latitude, longitude) pair.
        time (str, optional): Forecast valid time (ISO 8601). Use instead of initialization_time + forecast_hour.
        initialization_time (str, optional): Model initialization time (ISO 8601). Use with forecast_hour.
        forecast_hour (int, optional): Forecast hour offset from initialization_time.
        output_file (str, optional): Path to save the response data (.json or .csv)
        print_response (bool, optional): Whether to print a formatted table
        model (str, optional): Forecast model (default wm-6)

    Returns:
        dict: Sounding data including initialization_time, forecast_zero, time,
              forecast_hour, latitude, longitude, and data array of vertical levels
    """
    if isinstance(coordinates, tuple):
        if len(coordinates) != 2:
            raise ValueError('coordinates must contain exactly latitude and longitude')
        coordinates = f'{coordinates[0]},{coordinates[1]}'

    if not coordinates:
        print("To get an interpolated sounding you must provide coordinates.")
        return

    formatted_coordinates = coordinates.replace(" ", "")

    params = {"coordinates": formatted_coordinates}

    if time is None and (initialization_time is None or forecast_hour is None):
        print("Error: you must provide either time or initialization_time and forecast_hour.")
        return
    elif time is not None and initialization_time is not None and forecast_hour is not None:
        print("Warning: time, initialization_time, forecast_hour all provided; using initialization_time and forecast_hour.")

    if initialization_time is not None and forecast_hour is not None:
        params["initialization_time"] = parse_time(initialization_time, init_time_flag=True)
        params["forecast_hour"] = forecast_hour
    elif time:
        params["time"] = parse_time(time)

    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/point_forecast/interpolated_sounding", params=params)

    if output_file:
        save_arbitrary_response(output_file, response, csv_data_key='data')

    if print_response and response is not None:
        print(f"Initialization time: {response.get('initialization_time')}")
        print(f"Forecast zero: {response.get('forecast_zero')}")
        print(f"Time: {response.get('time')}")
        print(f"Forecast hour: {response.get('forecast_hour')}")
        print(f"Location: ({response.get('latitude')}, {response.get('longitude')})\n")

        keys = ['pressure_hpa', 'altitude_m', 'temperature_c', 'dewpoint_c', 'specific_humidity_kg_kg', 'wind_u_ms', 'wind_v_ms']
        headers = ['Pressure (hPa)', 'Altitude (m)', 'Temp (°C)', 'Dewpoint (°C)', 'Spec. Humidity (kg/kg)', 'Wind U (m/s)', 'Wind V (m/s)']
        print_table(response.get('data', []), keys=keys, headers=headers)

    return response


def get_point_forecasts_interpolated(coordinates, min_forecast_time=None, max_forecast_time=None, min_forecast_hour=None, max_forecast_hour=None, initialization_time=None, ens_member=None, variable=None, include_distribution=False, level=None, output_file=None, print_response=False, model='wm-6'):
    """
    Get interpolated point forecasts from the API.

    Args:
        coordinates (str | list): "lat,lon;lat,lon" string or list of tuples/strings/dicts
        min_forecast_time (str, optional): Minimum forecast time (ISO 8601 formats supported)
        max_forecast_time (str, optional): Maximum forecast time (ISO 8601 formats supported)
        min_forecast_hour (int, optional): Minimum forecast hour
        max_forecast_hour (int, optional): Maximum forecast hour
        initialization_time (str, optional): Initialization time (ISO 8601). If omitted, latest is used
        ens_member (str | int, optional): Ignored by the API; kept only for compatibility
        variable (str, optional): Comma-separated variable(s) to retrieve instead of the default set
                                  (e.g., "temperature_2m,dewpoint_2m"). Required when include_distribution
                                  is True, which allows only a single variable.
        include_distribution (bool, optional): Include distribution statistics (mean, std, percentiles). WM-6 only. Requires variable to be set.
        level (int, optional): Pressure level in hPa for upper-level variables (e.g., 500, 850).
                               The response keys these variables with the level appended (e.g., temperature_500).
        output_file (str, optional): Save response to .json or .csv (csv_data_key='forecasts')
        print_response (bool, optional): Print response summary to stdout
        model (str, optional): Forecast model (default wm-6)
    """

    formatted_coordinates = coordinates

    if isinstance(coordinates, list):
        coordinate_items = []
        for coordinate in coordinates:
            if isinstance(coordinate, (tuple, list)):
                if len(coordinate) != 2:
                    print("Coordinates should be tuples or lists with two elements: latitude and longitude.")
                    return
                coordinate_items.append(f"{coordinate[0]},{coordinate[1]}")
            elif isinstance(coordinate, str):
                coordinate_items.append(coordinate)
            elif isinstance(coordinate, dict):
                if 'latitude' in coordinate and 'longitude' in coordinate:
                    coordinate_items.append(f"{coordinate['latitude']},{coordinate['longitude']}")
                elif 'lat' in coordinate and 'lon' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['lon']}")
                elif 'lat' in coordinate and 'long' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['long']}")
                elif 'lat' in coordinate and 'lng' in coordinate:
                    coordinate_items.append(f"{coordinate['lat']},{coordinate['lng']}")
                else:
                    print("Coordinates should be dictionaries with keys 'latitude' and 'longitude'.")
                    return
        formatted_coordinates = ";".join(coordinate_items)

    formatted_coordinates = formatted_coordinates.replace(" ", "")
    if not formatted_coordinates:
        print("To get interpolated points forecasts you must provide coordinates.")
        return

    params = {"coordinates": formatted_coordinates}

    if min_forecast_time:
        params["min_forecast_time"] = parse_time(min_forecast_time)
    if max_forecast_time:
        params["max_forecast_time"] = parse_time(max_forecast_time)
    if min_forecast_hour is not None:
        params["min_forecast_hour"] = int(min_forecast_hour)
    if max_forecast_hour is not None:
        params["max_forecast_hour"] = int(max_forecast_hour)
    if initialization_time:
        params["initialization_time"] = parse_time(initialization_time, init_time_flag=True)
    if ens_member is not None:
        params["ens_member"] = ens_member
    if variable:
        params["variable"] = variable
    if include_distribution:
        params["include_distribution"] = 'true'
    if level is not None:
        params["level"] = int(level)

    if print_response:
        print("Generating interpolated point forecast...")

    # Note: interpolated endpoint uses underscore path: point_forecast/interpolated
    response = make_api_request(f"{MODELS_API_BASE_URL}/{_model_slug(model)}/point_forecast/interpolated", params=params)

    if output_file:
        save_arbitrary_response(output_file, response, csv_data_key='forecasts')

    if print_response and response is not None:
        removed_indices = set(response.get('filtered_coordinates', []))
        unformatted_coordinates = [
            coordinate for index, coordinate in enumerate(formatted_coordinates.split(';'))
            if index not in removed_indices
        ]
        forecasts = response.get('forecasts', [])

        default_keys = ['time', 'temperature_2m', 'dewpoint_2m', 'wind_u_10m', 'wind_v_10m', 'precipitation', 'pressure_msl', 'latitude', 'longitude']
        default_headers = ['Time', '2m Temperature (°C)', '2m Dewpoint (°C)', 'Wind U (m/s)', 'Wind V (m/s)', 'Precipitation (mm)', 'MSL Pressure (hPa)', 'Latitude', 'Longitude']

        keys = default_keys
        headers = default_headers
        requested = []
        first_row = next((group[0] for group in forecasts if group), None)
        if variable and first_row:
            # Show every requested variable, including level-suffixed keys like temperature_500.
            requested = [k for k in first_row if k not in ('time', 'latitude', 'longitude', 'distribution')]
            keys = ['time', *requested, 'latitude', 'longitude']
            headers = keys

        for i in range(min(len(forecasts), len(unformatted_coordinates))):
            latitude, longitude = unformatted_coordinates[i].split(',')
            print(f"\nForecast for ({latitude}, {longitude})")
            print_table(forecasts[i], keys=keys, headers=headers)

            distributions = [{'time': point.get('time'), **point['distribution']} for point in forecasts[i] if point.get('distribution')]
            if distributions:
                label = requested[0] if len(requested) == 1 else variable
                print(f"\nDistribution ({label}):")
                print_table(distributions, keys=list(dict.fromkeys(key for row in distributions for key in row)))

    return response
