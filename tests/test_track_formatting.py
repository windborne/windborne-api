"""Track exports for flights that cross the date line, without live calls."""
import json
import xml.etree.ElementTree as ET

import pytest

from windborne.track_formatting import save_track

GPX = '{http://www.topografix.com/GPX/1/1}'

EAST_TO_WEST = [
    {'latitude': 10.0, 'longitude': 178.0, 'transmit_time': '2026-11-01T00:00:00Z'},
    {'latitude': 13.0, 'longitude': -179.0, 'transmit_time': '2026-11-01T01:00:00Z'},
    {'latitude': 14.0, 'longitude': -178.0, 'transmit_time': '2026-11-01T02:00:00Z'},
]
WEST_TO_EAST = list(reversed(EAST_TO_WEST))


@pytest.mark.parametrize('track', [EAST_TO_WEST, WEST_TO_EAST])
def test_gpx_uses_time_key_when_track_crosses_date_line(track, tmp_path):
    output_path = tmp_path / 'flight.gpx'
    save_track(str(output_path), {'W-1234': track}, time_key='transmit_time')

    segments = ET.parse(output_path).getroot().findall(f'{GPX}trk/{GPX}trkseg')
    assert len(segments) == 2
    times = [time.text for segment in segments for time in segment.iter(f'{GPX}time')]
    assert times == [point['transmit_time'] for point in track]


@pytest.mark.parametrize('track,seams', [
    (EAST_TO_WEST, (180, -180)),
    (WEST_TO_EAST, (-180, 180)),
])
def test_geojson_splits_at_interpolated_crossing_latitude(track, seams, tmp_path):
    output_path = tmp_path / 'flight.geojson'
    save_track(str(output_path), {'W-1234': track}, time_key='transmit_time')

    geometry = json.loads(output_path.read_text())['features'][0]['geometry']
    first, second = geometry['coordinates']
    # From 178° to -179°, the crossing is two-thirds of the way from 10° to 13°.
    assert first[-1] == pytest.approx([seams[0], 12.0])
    assert second[0] == pytest.approx([seams[1], 12.0])
    assert len(first) + len(second) == len(track) + 2


@pytest.mark.parametrize('positions,expected', [
    ([(180, 10), (-179, 12)], [[[-180, 10], [-179, 12]]]),
    ([(179, 10), (-180, 12)], [[[179, 10], [180, 12]]]),
    ([(179, 10), (-180, 11), (179, 12)], [[[179, 10], [180, 11], [179, 12]]]),
    ([(179, 10), (180, 11), (-180, 12), (-179, 13)],
     [[[179, 10], [180, 11], [180, 12]], [[-180, 12], [-179, 13]]]),
    ([(180, 10), (-180, 10), (-179, 12)], [[[-180, 10], [-179, 12]]]),
])
def test_geojson_handles_points_on_the_date_line(positions, expected, tmp_path):
    output_path = tmp_path / 'flight.geojson'
    track = [
        {'longitude': lon, 'latitude': lat, 'time': f'2026-11-01T{i:02d}:00:00Z'}
        for i, (lon, lat) in enumerate(positions)
    ]
    save_track(str(output_path), {'W-1234': track})

    geometry = json.loads(output_path.read_text())['features'][0]['geometry']
    assert geometry['coordinates'] == expected


def test_geojson_with_empty_track_is_written(tmp_path):
    output_path = tmp_path / 'prediction.geojson'
    save_track(str(output_path), {'W-1234': []})

    feature = json.loads(output_path.read_text())['features'][0]
    assert feature['properties'] == {'id': 'W-1234', 'start_time': None, 'end_time': None}
    assert feature['geometry'] == {'type': 'MultiLineString', 'coordinates': []}
