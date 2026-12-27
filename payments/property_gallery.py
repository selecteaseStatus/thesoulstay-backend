"""Public property photos. Only these keys may be served from the private media bucket."""

GALLERY_FILES = {
    "living-room": "01-Start-here/01-Living-room-cover.jpg",
    "double-bedroom": "01-Start-here/02-Double-bedroom.jpg",
    "single-bedroom": "01-Start-here/03-Single-bedroom.jpg",
    "kitchen": "01-Start-here/04-Kitchen.jpg",
    "reading-corner": "01-Start-here/05-Reading-corner.jpg",
    "bedroom-ac": "01-Start-here/06-Bedroom-AC.jpg",
    "bedroom-seating": "01-Start-here/07-Bedroom-seating.jpg",
    "water-purifier": "01-Start-here/08-Sink-and-water-purifier.jpg",
}


def gallery_key(slug):
    if slug not in GALLERY_FILES:
        raise KeyError(slug)
    return f"property-gallery/v1/{slug}.jpg"
