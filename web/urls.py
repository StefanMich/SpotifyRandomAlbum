from django.urls import path

from .views import (
    add_to_queue,
    browse_albums,
    callback,
    create_playlist,
    delete_playlist,
    display_albums,
    display_from_playlist,
    display_playlists,
    login,
    logout,
    playlist_list,
    queue_album,
    setup,
)

urlpatterns = [
    path('', display_albums, name='display_albums'),
    path('albums/', display_albums, name='display_albums'),
    path('playlists/', display_playlists, name='display_playlists'),
    path(
        'playlist_albums/<str:playlist_id>',
        display_from_playlist,
        name='display_playlist_albums'
    ),
    path('queue_album/<str:album_id>/', queue_album, name='queue_album'),
    path('callback/', callback, name='callback'),
    path('login/', login, name='login'),
    path('logout/', logout, name='logout'),
    path('setup/', setup, name='setup'),
    # Album Queue UI — playlist CRUD
    path('queue/', playlist_list, name='queue_playlist_list'),
    path('queue/create/', create_playlist, name='queue_create_playlist'),
    path('queue/<int:pk>/delete/', delete_playlist, name='queue_delete_playlist'),
    # Album Queue UI — browse + add
    path('queue/<int:pk>/browse/', browse_albums, name='queue_browse'),
    path('queue/<int:pk>/add/<str:album_id>/', add_to_queue, name='queue_add_album'),
]
