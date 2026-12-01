"""Drive the Waveshare 2.13 inch V2 e-Paper panel over SPI."""

from typing import Any, Callable, Dict, Optional

from PIL import Image

from .render import HEIGHT, WIDTH

MODELS: Dict[str, Dict[str, Any]] = {
    "epd2in13_V2": {"width": WIDTH, "height": HEIGHT},
}


class PanelError(RuntimeError):
    """The panel could not be driven. The message says what to check."""


class EPaperPanel:
    """Full-refresh the panel from a rendered image.

    Each refresh runs the driver's init, display and sleep sequence. The
    driver's sleep closes SPI but keeps the GPIO objects, so repeated refreshes
    in one process are safe.
    """

    def __init__(
        self,
        model: str = "epd2in13_V2",
        *,
        driver_factory: Optional[Callable[[], Any]] = None,
    ) -> None:
        if model not in MODELS:
            known = ", ".join(sorted(MODELS))
            raise PanelError(f"unknown display model {model!r} (known: {known})")
        self.model = model
        self.size = (MODELS[model]["width"], MODELS[model]["height"])
        self._driver_factory = driver_factory

    def _driver(self) -> Any:
        if self._driver_factory is not None:
            return self._driver_factory()
        try:
            from .waveshare import epd2in13_V2
        except Exception as exc:  # missing spidev/gpiozero or SPI not enabled
            raise PanelError(
                "e-Paper driver unavailable; check that SPI is enabled "
                f"(dtparam=spi=on) and spidev and gpiozero are installed: {exc}"
            ) from exc
        return epd2in13_V2.EPD()

    def show(self, image: Image.Image) -> None:
        if image.size != self.size:
            raise PanelError(f"image is {image.size}, panel needs {self.size}")
        epd = self._driver()
        if epd.init(epd.FULL_UPDATE) == -1:
            raise PanelError("panel did not initialise; check the HAT is seated and wired")
        try:
            epd.display(epd.getbuffer(image))
        finally:
            epd.sleep()
