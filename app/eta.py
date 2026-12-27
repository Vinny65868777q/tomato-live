import math


def distance_km(lat1, lng1, lat2, lng2):

    # Earth's average radius in kilometres
    radius = 6371

    lat1, lng1, lat2, lng2 = map(
        math.radians,
        [lat1, lng1, lat2, lng2]
    )

    dlat = lat2 - lat1
    dlng = lng2 - lng1

    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1)
        * math.cos(lat2)
        * math.sin(dlng / 2) ** 2
    )

    return 2 * radius * math.asin(
        math.sqrt(min(1, a))
    )


def calculate_eta_seconds(distance):

    # Approximate road distance
    road_distance = distance * 1.3

    # Assumed average urban rider speed
    average_speed = 25

    # Convert travel time from hours to seconds
    return math.ceil(
        (road_distance / average_speed) * 3600
    )