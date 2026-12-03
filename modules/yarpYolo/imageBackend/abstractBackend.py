from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class Frame:
    rgb: Any             # owned by the backend: valid until the next read()
    stamp: Any
    depth: Any | None = None
    depth_stamp: Any | None = None
    orig_rgb: Any | None = None   # to send_results(): the input image, unprocessed (passthrough)


@dataclass(frozen=True)
class Intrinsics:
    """Pinhole intrinsics of the RGB camera, in pixels: focal lengths fx, fy and principal point cx, cy."""
    fx: float
    fy: float
    cx: float
    cy: float


class AbstractBackend(ABC):
    """Abstract base class for image backends."""

    @abstractmethod
    def initialize_inputs(self, rf) -> bool:
        """Performs the initialization of the input modules and any other necessary setup. Returns True if successful."""
        pass

    @abstractmethod
    def initialize_outputs(self, rf) -> bool:
        """Performs the initialization of the output modules and any other necessary setup. Returns True if successful."""
        pass

    @abstractmethod
    def get_images(self) -> Frame | None:
        """Uses the input modules to retrieve the images. Returns a Frame object with the images, or None if no new images are available."""
        pass

    @abstractmethod
    def send_results(self, results: Frame) -> bool:
        """Uses the output modules to send the results. Returns True if successful."""
        pass

    @abstractmethod
    def close(self) -> bool:
        """Closes the input and output modules and performs any necessary cleanup."""
        pass

    def get_intrinsics(self) -> Intrinsics | None:
        """Intrinsics of the RGB camera (the depth image is registered to it), or None if unknown.
        Valid after initialize_inputs()."""
        return None
