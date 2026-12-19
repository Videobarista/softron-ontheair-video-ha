"""Output preview camera for Softron OnTheAir Video.

Softron's own "Remote Output Preview" sample page polls
``/playback/thumbnail`` for a live look at the video output. As a camera
entity the frontend only fetches frames while someone is looking at the card,
so it costs nothing when nobody watches and never touches the recorder.
"""

from __future__ import annotations

from homeassistant.components.camera import Camera
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OnTheAirVideoConfigEntry
from .const import CONF_THUMBNAIL
from .coordinator import OnTheAirVideoCoordinator
from .entity import OnTheAirVideoEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: OnTheAirVideoConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the output preview, unless thumbnails are switched off."""
    if entry.options.get(CONF_THUMBNAIL, True):
        async_add_entities([OnTheAirVideoPreview(entry.runtime_data)])


class OnTheAirVideoPreview(OnTheAirVideoEntity, Camera):
    """Still frames of what is going out."""

    _attr_translation_key = "output_preview"

    def __init__(self, coordinator: OnTheAirVideoCoordinator) -> None:
        """Initialise the camera."""
        OnTheAirVideoEntity.__init__(self, coordinator, "output_preview")
        Camera.__init__(self)
        self.content_type = "image/jpeg"

    async def async_camera_image(
        self, width: int | None = None, height: int | None = None
    ) -> bytes | None:
        """Return the current output frame."""
        if not self.coordinator.last_update_success:
            return None
        result = await self.coordinator.client.async_get_thumbnail()
        if result is None:
            return None
        image, content_type = result
        self.content_type = content_type
        return image
