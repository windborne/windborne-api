import json

import pytest

from windborne.track_formatting import save_track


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
