import json
import xml.etree.ElementTree as ET
from unittest.mock import patch

from windborne import get_flight_path, get_predicted_path


# The flight crosses eastward, turns, and comes back across the date line.
FLIGHT = [
    {"longitude": 175, "latitude": 28, "transmit_time": "2026-07-31T23:30:00Z"},
    {"longitude": 177, "latitude": 30, "transmit_time": "2026-08-01T00:00:00Z"},
    {"longitude": -179, "latitude": 38, "transmit_time": "2026-08-01T01:00:00Z"},
    {"longitude": 175, "latitude": 50, "transmit_time": "2026-08-01T02:00:00Z"},
]


def test_gpx_preserves_transmission_times_across_date_line(tmp_path):
    output = tmp_path / "flight.gpx"
    with patch("windborne.observations_api.make_api_request", return_value={"flight_data": FLIGHT}):
        get_flight_path("mission", output_file=str(output))

    ns = {"g": "http://www.topografix.com/GPX/1/1"}
    segments = ET.parse(output).findall("g:trk/g:trkseg", ns)
    times = [[node.text for node in segment.findall("g:trkpt/g:time", ns)] for segment in segments]
    assert times == [
        ["2026-07-31T23:30:00Z", "2026-08-01T00:00:00Z"],
        ["2026-08-01T01:00:00Z"],
        ["2026-08-01T02:00:00Z"],
    ]


def test_geojson_follows_flight_across_date_line_in_both_directions(tmp_path):
    output = tmp_path / "flight.geojson"
    with patch("windborne.observations_api.make_api_request", return_value={"flight_data": FLIGHT}):
        get_flight_path("mission", output_file=str(output))

    feature, = json.loads(output.read_text())["features"]
    assert feature["geometry"] == {
        "type": "MultiLineString",
        "coordinates": [
            [[175, 28], [177, 30], [180, 36]],
            [[-180, 36], [-179, 38], [-180, 40]],
            [[180, 40], [175, 50]],
        ],
    }


def test_geojson_identifies_mission_even_when_prediction_is_empty(tmp_path):
    output = tmp_path / "prediction.geojson"
    responses = {
        "flying_missions.json": {"missions": [{"id": "mission", "name": "W-42"}]},
        "predicted_path.json": {"prediction": []},
    }

    def api_response(url, **kwargs):
        return responses[url.rsplit("/", 1)[-1]]

    with patch("windborne.observations_api.make_api_request", side_effect=api_response):
        get_predicted_path("mission", output_file=str(output))

    feature, = json.loads(output.read_text())["features"]
    assert feature["properties"] == {"id": "W-42", "start_time": None, "end_time": None}
    assert feature["geometry"] == {"type": "MultiLineString", "coordinates": []}
