from django.contrib import admin

from web.models import Playlist, PlaylistAlbum


@admin.register(Playlist)
class PlaylistAdmin(admin.ModelAdmin):
    list_display = ('name', 'user', 'current_album_id', 'created_at')
    list_filter = ('user',)


@admin.register(PlaylistAlbum)
class PlaylistAlbumAdmin(admin.ModelAdmin):
    list_display = ('album_name', 'artist_name', 'playlist', 'position', 'played')
    list_filter = ('played', 'playlist')
    search_fields = ('album_name', 'artist_name')
