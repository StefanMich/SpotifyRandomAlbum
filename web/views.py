from dataclasses import dataclass
from enum import Enum
import logging
import random
from concurrent.futures import ThreadPoolExecutor

from django.contrib.auth.models import User
from django.http import HttpResponseRedirect, HttpResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.templatetags.static import static
from django.views.decorators.http import require_http_methods

from exception_parser import SpotifyException
from spotify_logic.album import (
    get_album,
    get_album_tracks,
    get_current_playback,
    get_random_artist_album_list,
    get_saved_albums,
    get_saved_albums_list,
    playback_is_on_album,
    queue_tracks,
    queue_uris,
)
from spotify_logic.client import (
    spotify,
    get_token,
    token_callback,
    logout as client_logout,
)
from spotify_logic.playlist import (
    followed_playlists,
    get_random_album_from_playlist,
)
from spotify_logic.lastfm import get_album_playcount
from web.models import Playlist as PlaylistModel, PlaylistAlbum, PlaylistTrack

logger = logging.getLogger(__name__)

def get_cover_art_url(album):
    try:
        url = album['images'][0]['url']
    except IndexError:
        url = static('/web/no_cover_art.jpg')
    return url

class Album:
    def __init__(self, item_json, lastfm_username: str = None):
        # item_json can be an album object or a playlist track object which contains a track object
        is_track_object = 'track' in item_json and item_json['track'] is not None

        if is_track_object:
            track_data = item_json['track']
            album_data = track_data.get('album', {})
            self.title = album_data.get('name', 'Unknown Album')
            self.id = album_data.get('id')
            artists = track_data.get('artists', [])
            self.artist = artists[0]['name'] if artists else 'Unknown Artist'
        else:  # it's an album object
            self.title = item_json.get('name', 'Unknown Album')
            self.id = item_json.get('id')
            artists = item_json.get('artists', [])
            self.artist = artists[0]['name'] if artists else 'Unknown Artist'

        self.album_art_url = get_cover_art_url(item_json)
        self.playcount = get_album_playcount(self.artist, self.title, lastfm_username)

def get_lastfm_username(request) -> str:
    return request.COOKIES.get('lastfm_username', '')


@require_http_methods(['GET'])
def display_albums(request):
    try:
        client = spotify(request)
    except AttributeError as e:
        return HttpResponseRedirect(e.args[0])
    lastfm_username = get_lastfm_username(request)
    artist_name, other_albums, spotlight_album = prepare_albums(client, lastfm_username)

    return render(request, 'display_albums.html', {
        'spotlight_album': spotlight_album,
        'other_albums': other_albums,
        'artist': artist_name,
        'mode': 'album',
    })


def prepare_albums(client, lastfm_username: str = None, unused=None):
    artist, albums = get_random_artist_album_list(client)
    if not albums:
        logger.debug(f'No albums found for artist: {artist["name"]} {artist["id"]}')
        return prepare_albums(client, lastfm_username)
    logger.debug(f'Preparing artist: {artist["name"]} {artist["id"]}')
    saved = get_saved_albums(client, albums)
    weights = [3 if is_saved else 1 for is_saved in saved]


    with ThreadPoolExecutor() as executor:
        view_albums = list(executor.map(
            lambda item: Album(item, lastfm_username), albums))

    spotlight_album = random.choices(view_albums, weights=weights)[0]
    other_albums = [album for album in view_albums if album.id != spotlight_album.id]
    artist_name = artist['name']
    return artist_name, other_albums, spotlight_album


@require_http_methods(['GET', 'POST'])
def display_from_playlist(request, playlist_id):
    client = spotify(request)
    lastfm_username = get_lastfm_username(request)
    artist_name, other_albums, spotlight_album = prepare_from_playlist(
        client, playlist_id, lastfm_username)

    if request.htmx:
        template = 'album_rotator.html'
    else:
        template = 'display_albums.html'

    return render(request, template, {
        'spotlight_album': spotlight_album,
        'other_albums': other_albums,
        'artist': artist_name,
        'mode': 'playlist',
        'playlist_id': playlist_id,
    })


def prepare_from_playlist(client, playlist_id, lastfm_username: str = None):
    artist_name, album, other = get_random_album_from_playlist(client, playlist_id)
    return (artist_name,
            [Album(item, lastfm_username) for item in other],
            Album(album, lastfm_username))


class Mode(Enum):
    ALBUM = 'album', prepare_albums
    PLAYLIST = 'playlist', prepare_from_playlist

    def __new__(cls, identifier, func):
        obj = object.__new__(cls)
        obj._value_ = identifier
        obj.func = func
        return obj

    def __init__(self, identifier, func):
        self.identifier = self.name
        self.func = func


@require_http_methods(['POST'])
def queue_album(request, album_id):
    client = spotify(request)
    mode = request.POST.get('mode')
    playlist_id = request.POST.get('playlist_id', None)
    album = get_album(client, album_id)
    error = None
    try:
        queue_tracks(client, album)
    except SpotifyException as e:
        error = e.args[0]
    lastfm_username = get_lastfm_username(request)
    mode_func = Mode(mode).func

    if mode == 'album':
        artist_name, other_albums, spotlight_album = mode_func(
            client, lastfm_username, None)
    else:
        artist_name, other_albums, spotlight_album = mode_func(
            client, playlist_id, lastfm_username)

    return render(request, 'album_rotator.html', {
        'spotlight_album': spotlight_album,
        'other_albums': other_albums,
        'artist': artist_name,
        'error': error,
        'mode': mode,
        'playlist_id': playlist_id,
    })


class Playlist:
    def __init__(self, playlist_json):
        self.id = playlist_json['id']
        self.title = playlist_json['name']
        self.album_art_url = get_cover_art_url(playlist_json)


def display_playlists(request):
    try:
        client = spotify(request)
    except AttributeError as e:
        return HttpResponseRedirect(e.args[0])
    playlists = followed_playlists(client)
    playlists = [Playlist(playlist) for playlist in playlists['items']]
    return render(request, 'display_playlists.html', {'playlists': playlists, 'mode': 'playlist'})

def callback(request):
    token_callback(request)
    return HttpResponseRedirect('/')

def login(request):
    try:
        get_token(request)
    except AttributeError as e:
        return HttpResponseRedirect(e.args[0])
    return HttpResponseRedirect('/')

def logout(request):
    client_logout(request)
    return HttpResponseRedirect('/login')


@require_http_methods(['GET', 'POST'])
def setup(request):
    if request.method == 'POST':
        username = request.POST.get('lastfm_username', '').strip()
        response = HttpResponseRedirect('/')
        if username:
            response.set_cookie('lastfm_username', username, max_age=31536000)
        else:
            response.delete_cookie('lastfm_username')
        return response

    current_username = get_lastfm_username(request)
    return render(request, 'setup.html', {
        'current_username': current_username,
        'mode': 'setup',
    })


# ── Album Queue UI: Playlist CRUD (PR2) ──


def ensure_django_user(request):
    """Return the Django user for this session, creating one from the
    Spotify profile on first use."""
    if request.user.is_authenticated:
        return request.user
    from django.contrib.auth import login as auth_login
    client = spotify(request)
    spotify_id = client.me()['id']
    user, _ = User.objects.get_or_create(username=spotify_id)
    auth_login(request, user, backend='django.contrib.auth.backends.ModelBackend')
    return user


def get_user_playlist(request, pk):
    """Return a playlist owned by the current user, or 404."""
    user = ensure_django_user(request)
    return get_object_or_404(PlaylistModel, pk=pk, user=user)


@require_http_methods(['GET'])
def playlist_list(request):
    try:
        user = ensure_django_user(request)
    except AttributeError as e:
        return HttpResponseRedirect(e.args[0])
    playlists = PlaylistModel.objects.filter(user=user)
    return render(request, 'playlist_list.html', {
        'playlists': playlists,
        'mode': 'queue',
    })


@require_http_methods(['POST'])
def create_playlist(request):
    user = ensure_django_user(request)
    name = request.POST.get('name', '').strip() or 'Untitled Playlist'
    playlist = PlaylistModel.objects.create(user=user, name=name)
    return HttpResponseRedirect(f'/queue/{playlist.pk}/')


@require_http_methods(['POST'])
def delete_playlist(request, pk):
    playlist = get_user_playlist(request, pk)
    playlist.delete()
    return HttpResponseRedirect('/queue/')


# ── Album Queue UI: Browse + Add (PR3) ──


def _album_card_context(client, playlist, saved_album_item):
    """Build the template context for a single browse-album card."""
    album = saved_album_item['album']
    album_id = album['id']
    in_queue = PlaylistAlbum.objects.filter(
        playlist=playlist, album_id=album_id).exists()
    artists = album.get('artists', [])
    return {
        'album_id': album_id,
        'album_name': album.get('name', 'Unknown'),
        'artist_name': artists[0]['name'] if artists else 'Unknown Artist',
        'art_url': get_cover_art_url(album),
        'in_queue': in_queue,
        'playlist_id': playlist.pk,
    }


@require_http_methods(['GET'])
def browse_albums(request, pk):
    try:
        client = spotify(request)
        playlist = get_user_playlist(request, pk)
    except AttributeError as e:
        return HttpResponseRedirect(e.args[0])
    saved_items = get_saved_albums_list(client)
    cards = [_album_card_context(client, playlist, item) for item in saved_items]
    return render(request, 'browse_albums.html', {
        'playlist': playlist,
        'cards': cards,
        'mode': 'queue',
    })


@require_http_methods(['POST'])
def add_to_queue(request, pk, album_id):
    client = spotify(request)
    playlist = get_user_playlist(request, pk)
    album = client.album(album_id)
    artists = album.get('artists', [])
    album_entry, created = PlaylistAlbum.objects.get_or_create(
        playlist=playlist,
        album_id=album_id,
        defaults={
            'album_name': album.get('name', 'Unknown'),
            'artist_name': artists[0]['name'] if artists else 'Unknown Artist',
            'art_url': get_cover_art_url(album),
            'position': playlist.albums.count(),
        },
    )
    if created:
        tracks = album.get('tracks', {}).get('items', [])
        PlaylistTrack.objects.bulk_create([
            PlaylistTrack(
                album=album_entry,
                track_id=t['id'],
                name=t['name'],
                uri=t['uri'],
                track_number=t.get('track_number', i + 1),
            )
            for i, t in enumerate(tracks)
        ])
    card = _album_card_context(client, playlist, {'album': album})
    return render(request, 'browse_card_fragment.html', {'card': card})


# ── Album Queue UI: Queue management (PR4) ──


@require_http_methods(['GET'])
def album_queue(request, pk):
    try:
        playlist = get_user_playlist(request, pk)
    except AttributeError as e:
        return HttpResponseRedirect(e.args[0])
    albums = list(playlist.albums.all())
    current_album = None
    if playlist.current_album_id:
        current_album = next(
            (a for a in albums if a.album_id == playlist.current_album_id), None)
    return render(request, 'album_queue.html', {
        'playlist': playlist,
        'albums': albums,
        'current_album': current_album,
        'played_count': sum(1 for a in albums if a.played),
        'mode': 'queue',
    })


@require_http_methods(['POST'])
def remove_album(request, pk, album_id):
    playlist = get_user_playlist(request, pk)
    PlaylistAlbum.objects.filter(playlist=playlist, album_id=album_id).delete()
    if playlist.current_album_id == album_id:
        playlist.current_album_id = None
        playlist.save(update_fields=['current_album_id'])
    albums = list(playlist.albums.all())
    current_album = None
    if playlist.current_album_id:
        current_album = next(
            (a for a in albums if a.album_id == playlist.current_album_id), None)
    return render(request, 'queue_fragment.html', {
        'playlist': playlist,
        'albums': albums,
        'current_album': current_album,
        'played_count': sum(1 for a in albums if a.played),
    })


@require_http_methods(['POST'])
def remove_track(request, pk, track_id):
    playlist = get_user_playlist(request, pk)
    track = get_object_or_404(PlaylistTrack, pk=track_id, album__playlist=playlist)
    album_entry = track.album
    track.delete()
    return render(request, 'queue_album_item.html', {
        'album': album_entry,
        'playlist_id': playlist.pk,
        'is_current': playlist.current_album_id == album_entry.album_id,
    })


@require_http_methods(['POST'])
def clear_queue(request, pk):
    playlist = get_user_playlist(request, pk)
    playlist.albums.all().delete()
    playlist.current_album_id = None
    playlist.save(update_fields=['current_album_id'])
    return render(request, 'queue_fragment.html', {
        'playlist': playlist,
        'albums': [],
        'current_album': None,
        'played_count': 0,
    })


# ── Album Queue UI: Playback (PR5) ──


def _pick_next_album(playlist):
    """Pick a random unplayed album; reset played flags if all played."""
    unplayed = list(playlist.albums.filter(played=False))
    if not unplayed:
        playlist.albums.all().update(played=False)
        unplayed = list(playlist.albums.all())
    if not unplayed:
        return None
    return random.choice(unplayed)


@require_http_methods(['POST'])
def start_playback(request, pk):
    client = spotify(request)
    playlist = get_user_playlist(request, pk)
    error = None
    entry = _pick_next_album(playlist)
    if entry:
        uris = [t.uri for t in entry.tracks.all()]
        try:
            queue_uris(client, uris,
                       description=f"'{entry.album_name}' by '{entry.artist_name}'")
            entry.played = True
            entry.save(update_fields=['played'])
            playlist.current_album_id = entry.album_id
            playlist.save(update_fields=['current_album_id'])
        except SpotifyException as e:
            error = e.args[0]
    albums = list(playlist.albums.all())
    current_album = next(
        (a for a in albums if a.album_id == playlist.current_album_id), None)
    return render(request, 'queue_fragment.html', {
        'playlist': playlist,
        'albums': albums,
        'current_album': current_album,
        'played_count': sum(1 for a in albums if a.played),
        'error': error,
    })


@require_http_methods(['GET'])
def check_playback(request, pk):
    """HTMX poll endpoint: advance to next random album when current is done."""
    client = spotify(request)
    playlist = get_user_playlist(request, pk)
    if playlist.current_album_id:
        playback = get_current_playback(client)
        if not playback_is_on_album(playback, playlist.current_album_id):
            entry = _pick_next_album(playlist)
            if entry:
                uris = [t.uri for t in entry.tracks.all()]
                try:
                    queue_uris(client, uris,
                               description=f"'{entry.album_name}' by '{entry.artist_name}'")
                    entry.played = True
                    entry.save(update_fields=['played'])
                    playlist.current_album_id = entry.album_id
                    playlist.save(update_fields=['current_album_id'])
                except SpotifyException:
                    pass
    albums = list(playlist.albums.all())
    current_album = next(
        (a for a in albums if a.album_id == playlist.current_album_id), None)
    return render(request, 'queue_fragment.html', {
        'playlist': playlist,
        'albums': albums,
        'current_album': current_album,
        'played_count': sum(1 for a in albums if a.played),
    })
