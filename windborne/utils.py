import os
import re
from datetime import datetime, timezone
import dateutil.parser
import json
import csv


def to_unix_timestamp(date_string):
    """
    Converts a date string or integer to a UNIX timestamp.
    Supports various date formats and handles future dates gracefully.

    Args:
        date_string (str | int | None): The date string to convert or an integer UNIX timestamp.

    Returns:
        int | None: The UNIX timestamp or None if the input is None.
    """
    if date_string is None:
        return None
    if isinstance(date_string, int):
        return date_string  # If it's already an integer, return as is
    if isinstance(date_string, str):
        # Supported date formats
        formats = [
            "%Y-%m-%d %H:%M:%S",        # e.g., 2024-12-05 14:48:00
            "%Y-%m-%d_%H:%M",           # e.g., 2024-12-05_14:48
            "%Y-%m-%dT%H:%M:%S.%fZ",    # e.g., 2024-12-05T14:48:00.000Z
            "%Y-%m-%dT%H:%M:%SZ",       # e.g., 2024-12-05T14:48:00Z
            "%Y%m%d%H",                 # e.g., 2024120514
        ]
        for fmt in formats:
            try:
                dt = datetime.strptime(date_string, fmt).replace(tzinfo=timezone.utc)
                return int(dt.timestamp())
            except ValueError:
                continue

        # If no formats match, raise an error
        print("Invalid date format. Please use one of the supported formats:\n"
              "- YYYY-MM-DD HH:MM:SS\n"
              "- YYYY-MM-DD_HH:MM\n"
              "- YYYY-MM-DDTHH:MM:SS.fffZ\n"
              "- YYYY-MM-DDTHH:MM:SSZ\n"
              "- YYYYMMDDHH")
        exit(1)

# Supported date format
# Compact format YYYYMMDDHH
def parse_time(time, init_time_flag=None, require_past=False):
    """
    Normalize a timestamp without changing its precision or model run.

    init_time_flag is retained for compatibility. Initialization schedules vary
    by model, so the API determines whether a particular run is available.
    """
    if time is None:
        return None

    try:
        # Try parsing compact format first (YYYYMMDDHH)
        if re.match(r'^\d{10}$', time):
            try:
                parsed_date = datetime.strptime(time, "%Y%m%d%H")
            except (ValueError, OverflowError):
                print(f"Invalid date values in: {time}")
                print("Make sure your date values are valid")
                exit(2)

        else:
            try:
                parsed_date = dateutil.parser.parse(time)
            except (ValueError, OverflowError, TypeError):
                print(f"Invalid date format: {time}\n")
                print("Please use one of these formats:")
                print("  - Compact: 'YYYYMMDDHH' (e.g., 2024073112)")
                print("  - ISO: 'YYYY-MM-DDTHH' or 'YYYY-MM-DDTHH:MM:00'")
                exit(2)

        if require_past and parsed_date > datetime.now(parsed_date.tzinfo):
            print(f"Invalid date: {time} -- cannot be in the future")
            exit(2)

        if parsed_date.tzinfo is not None:
            parsed_date = parsed_date.astimezone(timezone.utc)
            return parsed_date.isoformat().replace('+00:00', 'Z')
        if parsed_date.microsecond:
            # The API treats naive times as UTC, but its fractional ISO parser
            # requires an explicit timezone.
            return parsed_date.isoformat() + 'Z'
        return parsed_date.isoformat()

    except Exception:
        print(f"Invalid date format: {time}")
        print("Please check your input format and try again")
        exit(2)


def parse_time_utc(time):
    """Normalize a timestamp like parse_time, marking a time without an offset as UTC."""
    normalized = parse_time(time)
    if normalized is None or normalized.endswith('Z'):
        return normalized
    return normalized + 'Z'


def _flatten_csv_row(row):
    flat = {}
    for key, value in row.items():
        if isinstance(value, dict):
            for nested_key, nested_value in value.items():
                flat[f'{key}_{nested_key}'] = nested_value
        else:
            flat[key] = value
    return flat


def save_arbitrary_response(output_file, response, csv_data_key=None):
    """
    Save Data API response data to a file in either JSON or CSV format.

    Args:
        output_file (str): The file path where the response will be saved.
        response (dict or list): The response data to save.
        csv_data_key (str, optional): Key to extract data for CSV. Defaults to None.
    """
    # Create directory path if it doesn't exist
    directory = os.path.dirname(output_file)
    if directory and not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)

    if '.' not in output_file:
        print("You have to provide a file type for your filename.")
        print("Supported formats:")
        print("  - .csv")
        print("  - .json")
        exit(2)
    elif not response:
        print("There are no available data to save to file.")
        exit(1)
    elif output_file.lower().endswith('.json'):
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(response, f, indent=4)
        print("Saved to", output_file)
    elif output_file.lower().endswith('.csv'):
        # Extract data for CSV if a key is provided
        data = response if not csv_data_key else response.get(csv_data_key, [])
        if not data:
            print("No data available to save to CSV.")
            return
        # Forecasts are grouped by location, then time. Keep every group and
        # identify its original request index even when the API filters points.
        if isinstance(data, list) and data and isinstance(data[0], list):
            removed = set(response.get('filtered_coordinates', [])) if isinstance(response, dict) else set()
            location_indices = [i for i in range(len(data) + len(removed)) if i not in removed]
            include_index = csv_data_key == 'forecasts' and len(data) + len(removed) > 1
            rows = []
            for index, group in zip(location_indices, data):
                if not isinstance(group, list) or not all(isinstance(row, dict) for row in group):
                    print("Unsupported data format for CSV.")
                    exit(5)
                for row in group:
                    row = dict(row)
                    if include_index:
                        row.setdefault('location_index', index)
                    rows.append(row)
            data = rows
            if not data:
                print("No data available to save to CSV.")
                return
        # Spread nested objects, such as a forecast's distribution, into
        # prefixed columns (distribution_mean, distribution_p_rain, ...).
        if isinstance(data, list) and all(isinstance(item, dict) for item in data):
            data = [_flatten_csv_row(row) for row in data]
        # If data is a list of dictionaries, write each dictionary as a row
        if isinstance(data, list) and all(isinstance(item, dict) for item in data):
            headers = list(dict.fromkeys(key for row in data for key in row))
        # If data is a dictionary, determine if it contains a list of dictionaries or is a flat dictionary
        elif isinstance(data, dict):
            # If the dictionary contains a list of dictionaries, use the keys of the first dictionary in the list as headers
            for key, value in data.items():
                if isinstance(value, list) and all(isinstance(item, dict) for item in value):
                    headers = list(dict.fromkeys(key for row in value for key in row))
                    data = value
                    break
            else:
                # If no lists of dictionaries are found, use the keys of the dictionary as headers
                headers = data.keys()
                data = [data]
        else:
            print("Unsupported data format for CSV.")
            exit(5)

        # Write data to CSV
        with open(output_file, mode='w', newline='', encoding='utf-8') as file:
            writer = csv.DictWriter(file, fieldnames=headers)
            writer.writeheader()
            for row in data:
                # If no value available write 'None'
                row_data = {k: 'None' if v is None or v == '' else v for k, v in row.items()}
                writer.writerow(row_data)
            print("Saved to", output_file)
    else:
        print("Unsupported file format. Please use either .json or .csv.")
        exit(4)


def print_table(data, keys=None, headers=None):
    if len(data) == 0:
        print("No data found")
        return

    if keys is None:
        keys = list(data[0].keys())

    if headers is None:
        headers = keys

    # headers = ["Index", "Mission ID", "Mission Name"]
    rows = [
        [
            str(value.get(key)) if key != 'i' else str(i)
            for key in keys
        ]
        for i, value in enumerate(data, start=1)
    ]

    # Calculate column widths
    col_widths = [max(len(cell) for cell in col) + 2 for col in zip(headers, *rows)]

    # Display table
    print("".join(f"{headers[i]:<{col_widths[i]}}" for i in range(len(headers))))
    print("".join("-" * col_width for col_width in col_widths))
    for row in rows:
        print("".join(f"{row[i]:<{col_widths[i]}}" for i in range(len(row))))
