"""Pluggable effect layer registry for runtime discovery, instantiation, and UI schema listing."""

from __future__ import annotations

from collections.abc import Iterable
import inspect
from typing import Any

from openrgb_ring_synth.compositor.base import EffectLayer, LayerTypeInfo
from openrgb_ring_synth.models import LayerSpec


class LayerRegistry:
    """Extensible registry mapping `layer_type` strings to `EffectLayer` implementations."""

    def __init__(self, layers: Iterable[type[EffectLayer]] = ()) -> None:
        self._layers: dict[str, type[EffectLayer]] = {}
        for layer_cls in layers:
            self.register(layer_cls)

    def register(
        self,
        layer_cls: type[EffectLayer],
        *,
        overwrite: bool = False,
    ) -> type[EffectLayer]:
        """Register an `EffectLayer` subclass; may also be used as a class decorator."""
        if not isinstance(layer_cls, type) or not issubclass(layer_cls, EffectLayer):
            raise TypeError(f"Expected EffectLayer subclass, got {layer_cls!r}")
        if inspect.isabstract(layer_cls):
            raise TypeError(
                f"Cannot register abstract EffectLayer class {layer_cls.__name__!r}"
            )

        layer_type = getattr(layer_cls, "layer_type", None)
        if not isinstance(layer_type, str) or not layer_type.strip():
            raise ValueError(f"{layer_cls.__name__}.layer_type must be a non-empty string")

        metadata = getattr(layer_cls, "metadata", None)
        if not isinstance(metadata, LayerTypeInfo):
            raise TypeError(f"{layer_cls.__name__}.metadata must be a LayerTypeInfo instance")
        if metadata.layer_type != layer_type:
            raise ValueError(
                f"{layer_cls.__name__}.metadata.layer_type ({metadata.layer_type!r}) "
                f"does not match layer_type ({layer_type!r})"
            )

        if not overwrite and layer_type in self._layers:
            raise ValueError(f"Layer type {layer_type!r} is already registered")
        self._layers[layer_type] = layer_cls
        return layer_cls

    def unregister(self, layer_type: str) -> None:
        """Remove a registered layer type from the registry."""
        if layer_type not in self._layers:
            raise KeyError(f"Unknown layer type {layer_type!r}")
        del self._layers[layer_type]

    def has(self, layer_type: str) -> bool:
        return layer_type in self._layers

    def __contains__(self, layer_type: object) -> bool:
        return isinstance(layer_type, str) and layer_type in self._layers

    def __len__(self) -> int:
        return len(self._layers)

    def list_types(self) -> tuple[str, ...]:
        """Return all registered layer type IDs in deterministic sorted order."""
        return tuple(sorted(self._layers.keys()))

    def get_class(self, layer_type: str) -> type[EffectLayer]:
        if layer_type not in self._layers:
            raise KeyError(f"Unknown layer type {layer_type!r}")
        return self._layers[layer_type]

    def get_metadata(self, layer_type: str) -> LayerTypeInfo:
        return self.get_class(layer_type).metadata

    def describe_all(self) -> list[dict[str, Any]]:
        """Return JSON-serializable metadata descriptors for all registered layer types."""
        return [self._layers[name].metadata.to_dict() for name in self.list_types()]

    def validate_spec(self, spec: LayerSpec, *, strict: bool = False) -> dict[str, Any]:
        """Validate `spec.type` and `spec.params` against the registered layer metadata."""
        if not isinstance(spec, LayerSpec):
            raise TypeError(f"validate_spec expects LayerSpec, got {type(spec).__name__}")
        metadata = self.get_metadata(spec.type)
        return metadata.validate_params(spec.params, strict=strict)

    def create(self, spec: LayerSpec, **kwargs: Any) -> EffectLayer:
        """Instantiate the registered `EffectLayer` for `spec`."""
        if not isinstance(spec, LayerSpec):
            raise TypeError(f"create expects LayerSpec, got {type(spec).__name__}")
        layer_cls = self.get_class(spec.type)
        return layer_cls(spec, **kwargs)


def create_default_registry() -> LayerRegistry:
    """Build a fresh `LayerRegistry` populated with all built-in effect layers."""
    from openrgb_ring_synth.compositor.layers import BUILTIN_LAYERS

    return LayerRegistry(BUILTIN_LAYERS)
