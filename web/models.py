from django.contrib.auth.models import User
from django.db import models


class Playlist(models.Model):
    user = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='playlists')
    name = models.CharField(max_length=255)
    current_album_id = models.CharField(max_length=255, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.name} ({self.user.username})'


class PlaylistAlbum(models.Model):
    playlist = models.ForeignKey(
        Playlist, on_delete=models.CASCADE, related_name='albums')
    album_id = models.CharField(max_length=255)
    album_name = models.CharField(max_length=512)
    artist_name = models.CharField(max_length=512)
    art_url = models.URLField(max_length=2048, blank=True)
    position = models.PositiveIntegerField(default=0)
    played = models.BooleanField(default=False)

    class Meta:
        unique_together = ('playlist', 'album_id')
        ordering = ['position']

    def __str__(self):
        return f'{self.album_name} by {self.artist_name}'


class PlaylistTrack(models.Model):
    album = models.ForeignKey(
        PlaylistAlbum, on_delete=models.CASCADE, related_name='tracks')
    track_id = models.CharField(max_length=255)
    name = models.CharField(max_length=512)
    uri = models.CharField(max_length=255)
    track_number = models.PositiveIntegerField(default=0)

    class Meta:
        unique_together = ('album', 'track_id')
        ordering = ['track_number']

    def __str__(self):
        return f'{self.track_number}. {self.name}'
