import random
from time import sleep

from exception_parser import parse_exception
from spotify_logic.client import (
    spotify,
)
from spotify_logic.artist import followed_artists


def get_album(client, album_id):
    return client.album(album_id)


def get_saved_albums_list(client, limit=50):
    """Return all saved (liked) albums, walking pagination."""
    albums = []
    result = client.current_user_saved_albums(limit=limit)
    albums.extend(result['items'])
    while result['next']:
        result = client.next(result)
        albums.extend(result['items'])
    return albums


def get_album_tracks(client, album_id):
    """Return the track list for an album."""
    album = client.album(album_id)
    return album['tracks']['items']


def get_current_playback(client):
    """Return the current playback state, or None if nothing is playing."""
    try:
        return client.current_playback()
    except Exception:
        return None


def playback_is_on_album(playback, album_id):
    """True if the currently playing track belongs to the given album."""
    if not playback or not playback.get('is_playing'):
        return False
    item = playback.get('item')
    if not item:
        return False
    album = item.get('album', {})
    return album.get('id') == album_id


def get_random_album(client, artists):
    while True:
        picked_artist = random.choice(artists)
        albums = client.artist_albums(
            picked_artist['id'], album_type='album')
        if albums['items']:
            break
    return random.choice(albums['items'])['id']


def get_random_artist_album_list(client):
    artist_list = followed_artists(client)
    picked_artist = random.choice(artist_list)
    albums = client.artist_albums(
        picked_artist['id'], album_type='album')['items']
    return picked_artist, albums


def get_saved_albums(client, albums):
    saved = client.current_user_saved_albums_contains(
        [album['id'] for album in albums])
    return saved


def album_description(album):
    name = album["name"]
    album = album["artists"][0]["name"]
    return f"'{name}' by '{album}'"


def queue_tracks(client, album):
    print(f'Queueing {album_description(album)}\n')
    for track in album['tracks']['items']:
        try:
            client.add_to_queue(track['uri'])
        except Exception as e:
            raise parse_exception(e)
        sleep(1)  # without this, tracks might be queued in wrong order.
        # Find better way to ensure correct order


def queue_uris(client, uris, description=''):
    """Queue a list of Spotify track URIs in order."""
    if description:
        print(f'Queueing {description}\n')
    for uri in uris:
        try:
            client.add_to_queue(uri)
        except Exception as e:
            raise parse_exception(e)
        sleep(1)
