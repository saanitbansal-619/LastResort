"""Photographs for Last Resort Hotels.

Operational records come from last_resort_v3.db. This file only names
the images already used by the approved design. The database has no
image column.
"""

# Image files saved from the same Unsplash photos the Figma file used.
PHOTOS = {
    "hero": "images/hero.jpg",
    "tahoe": "images/tahoe.jpg",
    "tahoe_alt": "images/tahoe-alt.jpg",
    "sedona": "images/sedona.jpg",
    "sedona_alt": "images/sedona-alt.jpg",
    "room1": "images/room-1.jpg",
    "room2": "images/room-2.jpg",
    "room3": "images/room-3.jpg",
    "room4": "images/room-4.jpg",
    "dining": "images/dining.jpg",
    "spa": "images/spa.jpg",
    "events": "images/events.jpg",
}


def room_photo(property_name, room_label):
    """Pick one of the four existing room photographs.

    The same photo is reused for every room of a label, which is how
    the prototype cards were built.
    """
    if room_label == "Luxury Suite":
        return PHOTOS["room3"]
    if room_label == "Double Queen":
        return PHOTOS["room2"]
    if property_name == "Sedona":
        return PHOTOS["room4"]
    return PHOTOS["room1"]
