"""Zero-bleed compositor tests proving discrete hue purity, gamma, caps, and live mutations."""

from __future__ import annotations

from dataclasses import replace

import pytest

from openrgb_ring_synth.compositor.audio_comet_layer import AudioCometLayer
from openrgb_ring_synth.compositor.base import (
    EffectLayer,
    LayerOutput,
    LayerPixel,
    LayerTypeInfo,
    ParamSchema,
    ParamType,
)
from openrgb_ring_synth.compositor.engine import (
    ZeroBleedCompositor,
    apply_intensity_and_gamma,
)
from openrgb_ring_synth.compositor.registry import create_default_registry
from openrgb_ring_synth.models import (
    BLACK,
    AudioFrame,
    BandSignal,
    BlendMode,
    LayerSpec,
    Preset,
    RgbColor,
    Topology,
)
from openrgb_ring_synth.topology.store import create_default_halo2_topology

BLUE_ICE = RgbColor.from_hex("#38A6FF")
NEON_GREEN = RgbColor.from_hex("#39FF14")
DEEP_RED = RgbColor.from_hex("#FF1E3C")
PURE_RED = RgbColor.from_hex("#FF0000")
PURE_GREEN = RgbColor.from_hex("#00FF00")
PURE_BLUE = RgbColor.from_hex("#0000FF")


class _ConstantIntensityLayer(EffectLayer):
    """Deterministic test plugin emitting exact `(spec.color, params['alpha'])` across all LEDs."""

    layer_type = "test_const"
    metadata = LayerTypeInfo(
        layer_type="test_const",
        display_name="Test Constant",
        description="Deterministic uniform test layer for zero-bleed alpha sweeps.",
        params=(
            ParamSchema(
                name="alpha",
                label="Alpha",
                value_type=ParamType.FLOAT,
                default=1.0,
                min_value=0.0,
                max_value=1.0,
            ),
            ParamSchema(
                name="oob_led",
                label="Out-of-Bounds LED",
                value_type=ParamType.INT,
                default=-1,
                min_value=-1,
                max_value=9999,
            ),
        ),
    )

    def reset(self) -> None:
        return None

    def render(self, dt: float, audio_frame: AudioFrame, topology: Topology) -> LayerOutput:
        self._validate_render_args(dt, audio_frame, topology)
        alpha: float = self._params["alpha"]
        pixels = {idx: LayerPixel(self._spec.color, alpha) for idx in range(topology.total_leds)}
        oob_led: int = self._params["oob_led"]
        if oob_led >= 0:
            pixels[oob_led] = LayerPixel(self._spec.color, 1.0)
        return LayerOutput(pixels)


def _matches_single_locked_hue(
    pixel: RgbColor,
    base: RgbColor,
    *,
    gamma: float,
) -> bool:
    """Verify `pixel` is an exact brightness-scaled version of `base` at `gamma` (<= 1 LSB).

    Because `apply_intensity_and_gamma(base, s, gamma)` produces
    `round(((base_c / 255) * s) ** gamma * 255) == round(base_gamma_c * (s ** gamma))`,
    estimating `scale = max_channel(pixel) / max_channel(base_gamma_float)` must
    reconstruct EVERY RGB channel of `pixel` within 1 integer quantization step!
    Any cross-hue blend (e.g., purple/pink/teal/yellow hybrid) fails decisively.
    """
    if pixel.is_black():
        return True
    base_g = (
        ((base.r / 255.0) ** gamma) * 255.0,
        ((base.g / 255.0) ** gamma) * 255.0,
        ((base.b / 255.0) ** gamma) * 255.0,
    )
    dominant_idx = max(range(3), key=lambda i: base_g[i])
    dominant_base = base_g[dominant_idx]
    if dominant_base <= 0.0:
        return False
    px = pixel.as_tuple()
    scale = px[dominant_idx] / dominant_base
    if scale < 0.0 or scale > 1.02:
        return False
    for ch in range(3):
        expected = base_g[ch] * scale
        if abs(px[ch] - expected) > 1.05:
            return False
    return True


def _assert_zero_cross_hue_bleed(
    colors: tuple[RgbColor, ...],
    allowed_bases: tuple[RgbColor, ...],
    *,
    gamma: float,
) -> None:
    for led_idx, pixel in enumerate(colors):
        if pixel.is_black():
            continue
        matched = any(_matches_single_locked_hue(pixel, base, gamma=gamma) for base in allowed_bases)
        assert matched, (
            f"Cross-hue bleed detected on LED {led_idx}: got {pixel.to_hex()} {pixel.as_tuple()}, "
            f"which matches none of {[b.to_hex() for b in allowed_bases]} at gamma={gamma}"
        )


class TestZeroBleedCompositingInvariant:
    @pytest.mark.parametrize(
        ("color_a", "color_b"),
        [
            (BLUE_ICE, NEON_GREEN),
            (DEEP_RED, NEON_GREEN),
            (PURE_RED, PURE_GREEN),
            (PURE_BLUE, PURE_GREEN),
        ],
    )
    @pytest.mark.parametrize("blend_mode", [BlendMode.REPLACE, BlendMode.FADE_BLACK])
    @pytest.mark.parametrize("gamma", [1.0, 2.2])
    def test_exhaustive_alpha_sweep_never_produces_hybrid_hue(
        self,
        color_a: RgbColor,
        color_b: RgbColor,
        blend_mode: BlendMode,
        gamma: float,
    ) -> None:
        topo = create_default_halo2_topology()
        registry = create_default_registry()
        registry.register(_ConstantIntensityLayer)

        preset = Preset(
            id="sweep",
            name="Zero Bleed Sweep",
            gamma=gamma,
            master_brightness=1.0,
            layers=(
                LayerSpec(
                    id="layer_a",
                    type="test_const",
                    color=color_a,
                    brightness_cap=1.0,
                    blend_mode=BlendMode.REPLACE,
                    params={"alpha": 1.0},
                ),
                LayerSpec(
                    id="layer_b",
                    type="test_const",
                    color=color_b,
                    brightness_cap=0.55,
                    blend_mode=blend_mode,
                    params={"alpha": 0.0},
                ),
            ),
        )
        compositor = ZeroBleedCompositor(preset, registry=registry)
        frame_audio = AudioFrame.silent(timestamp=0.0)

        for step in range(101):
            alpha = step / 100.0
            compositor.update_layer_params("layer_b", {"alpha": alpha})
            frame = compositor.render(1 / 60, frame_audio, topo)

            _assert_zero_cross_hue_bleed(frame.preview_colors, (color_a, color_b), gamma=1.0)
            _assert_zero_cross_hue_bleed(frame.led_colors, (color_a, color_b), gamma=gamma)

            # Bit-exact orthogonality check for pure primary pairs: never two non-zero channels!
            if color_a == PURE_RED and color_b == PURE_GREEN:
                for px in (*frame.preview_colors, *frame.led_colors):
                    assert not (px.r > 0 and px.g > 0)
                    assert px.b == 0
            if color_a == PURE_BLUE and color_b == PURE_GREEN:
                for px in (*frame.preview_colors, *frame.led_colors):
                    assert not (px.b > 0 and px.g > 0)
                    assert px.r == 0

    def test_fade_black_transitions_strictly_through_black_at_midpoint(self) -> None:
        topo = create_default_halo2_topology()
        registry = create_default_registry()
        registry.register(_ConstantIntensityLayer)

        preset = Preset(
            id="fade_check",
            name="Fade Through Black Check",
            gamma=1.0,
            layers=(
                LayerSpec(id="base", type="test_const", color=BLUE_ICE, params={"alpha": 1.0}),
                LayerSpec(
                    id="overlay",
                    type="test_const",
                    color=NEON_GREEN,
                    brightness_cap=0.55,
                    blend_mode=BlendMode.FADE_BLACK,
                    params={"alpha": 0.0},
                ),
            ),
        )
        compositor = ZeroBleedCompositor(preset, registry=registry, fade_black_midpoint=0.5)
        silent = AudioFrame.silent()

        # alpha = 0.25 -> underlying blue-ice dimmed to 50%, winner is still 'base'.
        compositor.update_layer_params("overlay", {"alpha": 0.25})
        f_low = compositor.render(0.0, silent, topo)
        assert f_low.winning_layers[0] == "base"
        assert f_low.preview_colors[0] == BLUE_ICE.scaled(0.5)

        # alpha = 0.50 -> exact #000000 zero-crossing!
        compositor.update_layer_params("overlay", {"alpha": 0.50})
        f_mid = compositor.render(0.0, silent, topo)
        assert f_mid.preview_colors[0] == BLACK
        assert f_mid.led_colors[0] == BLACK
        assert f_mid.winning_layers[0] is None

        # alpha = 0.75 -> pure neon-green rising to 0.5 * 0.55 = 0.275, winner is 'overlay'.
        compositor.update_layer_params("overlay", {"alpha": 0.75})
        f_high = compositor.render(0.0, silent, topo)
        assert f_high.winning_layers[0] == "overlay"
        assert f_high.preview_colors[0] == NEON_GREEN.scaled(0.5 * 0.55)

        # alpha = 1.00 -> full capped neon-green at 0.55.
        compositor.update_layer_params("overlay", {"alpha": 1.0})
        f_peak = compositor.render(0.0, silent, topo)
        assert f_peak.winning_layers[0] == "overlay"
        assert f_peak.preview_colors[0] == NEON_GREEN.scaled(0.55)

    @pytest.mark.parametrize("blend_mode", [BlendMode.REPLACE, BlendMode.FADE_BLACK])
    def test_real_comet_plus_bass_flash_never_bleeds_across_full_cycle(
        self,
        blend_mode: BlendMode,
    ) -> None:
        topo = create_default_halo2_topology()
        preset = Preset(
            id="comet_flash",
            name="Comet + Bass Flash",
            gamma=2.2,
            layers=(
                LayerSpec(
                    id="comet",
                    type="audio_comet",
                    zone_id="all",
                    color=BLUE_ICE,
                    brightness_cap=1.0,
                    blend_mode=BlendMode.REPLACE,
                    params={"base_speed": 0.5, "tail_length": 0.6},
                ),
                LayerSpec(
                    id="flash",
                    type="band_flash",
                    zone_id="all",
                    band_id="sub_bass",
                    color=NEON_GREEN,
                    brightness_cap=0.55,
                    blend_mode=blend_mode,
                    params={"hold_ms": 20.0, "decay_ms": 150.0},
                ),
            ),
        )
        compositor = ZeroBleedCompositor(preset)

        saw_blue = False
        saw_green = False
        for idx in range(40):
            if idx == 5:
                audio = AudioFrame(
                    timestamp=idx / 60.0,
                    rms=0.9,
                    peak=1.0,
                    bands={"sub_bass": BandSignal("sub_bass", level=0.95, onset=True, onset_strength=1.0)},
                    is_silent=False,
                )
            else:
                audio = AudioFrame.silent(timestamp=idx / 60.0, band_ids=("sub_bass",))

            frame = compositor.render(1 / 60.0, audio, topo)
            _assert_zero_cross_hue_bleed(frame.preview_colors, (BLUE_ICE, NEON_GREEN), gamma=1.0)
            _assert_zero_cross_hue_bleed(frame.led_colors, (BLUE_ICE, NEON_GREEN), gamma=2.2)
            if "comet" in frame.winning_layers:
                saw_blue = True
            if "flash" in frame.winning_layers:
                saw_green = True

        assert saw_blue and saw_green


class TestBrightnessCapsMasterAndGamma:
    def test_brightness_cap_master_brightness_and_gamma_behavior(self) -> None:
        topo = create_default_halo2_topology()
        preset = Preset(
            id="gamma_caps",
            name="Gamma & Caps",
            gamma=2.2,
            master_brightness=0.8,
            layers=(
                LayerSpec(
                    id="base_red",
                    type="solid",
                    zone_id="inner_ring",
                    color=PURE_RED,
                    brightness_cap=1.0,
                ),
                LayerSpec(
                    id="cap_green",
                    type="solid",
                    zone_id="outer_ring",
                    color=PURE_GREEN,
                    brightness_cap=0.55,
                ),
            ),
        )
        compositor = ZeroBleedCompositor(preset)
        frame = compositor.render(1 / 60.0, AudioFrame.silent(), topo)

        # Inner ring: pure red scaled by 0.8 (preview) and gamma 2.2 (led), G=B=0 strictly!
        assert frame.preview_colors[0] == apply_intensity_and_gamma(PURE_RED, 0.8, 1.0)
        assert frame.led_colors[0] == apply_intensity_and_gamma(PURE_RED, 0.8, 2.2)
        assert frame.led_colors[0].r < frame.preview_colors[0].r
        assert frame.led_colors[0].g == 0 and frame.led_colors[0].b == 0

        # Outer ring: pure green capped at 0.55 * 0.8 = 0.44, R=B=0 strictly!
        expected_eff = 0.55 * 0.8
        assert frame.preview_colors[8] == apply_intensity_and_gamma(PURE_GREEN, expected_eff, 1.0)
        assert frame.led_colors[8] == apply_intensity_and_gamma(PURE_GREEN, expected_eff, 2.2)
        assert frame.led_colors[8].g < frame.preview_colors[8].g
        assert frame.led_colors[8].r == 0 and frame.led_colors[8].b == 0

        # At intensity=1.0, apply_intensity_and_gamma matches models.RgbColor.with_gamma exactly.
        assert apply_intensity_and_gamma(BLUE_ICE, 1.0, 2.2) == BLUE_ICE.with_gamma(2.2)

        # master_brightness = 0.0 outputs exact BLACK everywhere.
        compositor.set_master_brightness(0.0)
        dark = compositor.render(1 / 60.0, AudioFrame.silent(), topo)
        assert all(c == BLACK for c in dark.preview_colors)
        assert all(c == BLACK for c in dark.led_colors)

    def test_zero_brightness_cap_and_disabled_layers_do_not_mask_base(self) -> None:
        topo = create_default_halo2_topology()
        preset = Preset(
            id="mask_check",
            name="Mask Check",
            gamma=1.0,
            layers=(
                LayerSpec(id="base", type="solid", zone_id="all", color=BLUE_ICE),
                LayerSpec(id="zero_cap", type="solid", zone_id="all", color=NEON_GREEN, brightness_cap=0.0),
                LayerSpec(id="muted", type="solid", zone_id="all", color=DEEP_RED, enabled=False),
            ),
        )
        compositor = ZeroBleedCompositor(preset)
        frame = compositor.render(1 / 60.0, AudioFrame.silent(), topo)
        assert all(c == BLUE_ICE for c in frame.preview_colors)
        assert all(w == "base" for w in frame.winning_layers)


class TestCompositorLifecycleAndCustomPlugin:
    def test_live_updates_blackout_atomic_rollback_and_oob_safety(self) -> None:
        topo = create_default_halo2_topology()
        registry = create_default_registry()
        registry.register(_ConstantIntensityLayer)

        preset = Preset(
            id="live_test",
            name="Live Test",
            gamma=2.2,
            layers=(
                LayerSpec(
                    id="orbit",
                    type="audio_comet",
                    zone_id="outer_ring",
                    color=BLUE_ICE,
                    params={"base_speed": 0.5},
                ),
            ),
        )
        compositor = ZeroBleedCompositor(preset, registry=registry)
        compositor.render(0.25, AudioFrame.silent(), topo)
        orbit_layer = compositor.get_layer("orbit")
        assert isinstance(orbit_layer, AudioCometLayer)
        phase_before = orbit_layer.base_phase
        assert phase_before == pytest.approx(0.125)

        # Live parameter update preserves orbital phase.
        compositor.update_layer_params("orbit", {"tail_length": 0.7})
        assert orbit_layer.base_phase == pytest.approx(phase_before)
        assert compositor.preset.get_layer("orbit").params["tail_length"] == 0.7

        # Invalid live update rolls back atomically without corrupting active preset or layer.
        with pytest.raises(ValueError):
            compositor.update_layer_params("orbit", {"tail_length": 99.0})
        assert compositor.preset.get_layer("orbit").params["tail_length"] == 0.7
        assert orbit_layer.base_phase == pytest.approx(phase_before)

        # Invalid preset swap rolls back atomically.
        bad_preset = Preset(
            id="broken",
            name="Broken",
            layers=(LayerSpec(id="x", type="nonexistent_layer_type"),),
        )
        with pytest.raises(KeyError):
            compositor.set_preset(bad_preset)
        assert compositor.preset.id == "live_test"

        # Blackout forces all LEDs to BLACK cleanly.
        compositor.set_blackout(True)
        black_frame = compositor.render(0.05, AudioFrame.silent(), topo)
        assert black_frame.blackout is True
        assert all(c == BLACK for c in black_frame.led_colors)
        assert all(c == BLACK for c in black_frame.preview_colors)
        compositor.set_blackout(False)

        # Custom plugin emitting an out-of-bounds LED index is safely clipped.
        custom_preset = Preset(
            id="custom",
            name="Custom Plugin",
            gamma=1.0,
            layers=(
                LayerSpec(
                    id="const_oob",
                    type="test_const",
                    color=DEEP_RED,
                    params={"alpha": 1.0, "oob_led": 999},
                ),
            ),
        )
        compositor.set_preset(custom_preset)
        custom_frame = compositor.render(0.016, AudioFrame.silent(), topo)
        assert len(custom_frame) == topo.total_leds
        assert all(c == DEEP_RED for c in custom_frame.led_colors)

        # set_preset(preserve_matching_layers=True) retains matching layer state.
        compositor.set_preset(preset)
        compositor.render(0.2, AudioFrame.silent(), topo)
        saved_phase = compositor.get_layer("orbit").base_phase  # type: ignore[attr-defined]
        tweaked = replace(
            preset,
            id="live_test_v2",
            layers=(replace(preset.layers[0], color=NEON_GREEN),),
        )
        compositor.set_preset(tweaked, preserve_matching_layers=True)
        assert compositor.preset.id == "live_test_v2"
        assert compositor.get_layer("orbit").base_phase == pytest.approx(saved_phase)  # type: ignore[attr-defined]
        assert compositor.get_layer("orbit").spec.color == NEON_GREEN
