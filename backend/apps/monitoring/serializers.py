from rest_framework import serializers

from .models import SystemSample


class SystemSampleSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemSample
        exclude = ["id"]
