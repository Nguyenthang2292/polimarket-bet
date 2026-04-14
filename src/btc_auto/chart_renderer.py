from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


class ChartRenderError(RuntimeError):
    pass


class CandleChartRenderer:
    def __init__(self, *, width: int = 960, height: int = 640) -> None:
        self._width = max(480, int(width))
        self._height = max(320, int(height))
        self._font = ImageFont.load_default()

    def render(
        self,
        *,
        candles: list[list[float]],
        symbol: str,
        indicator_direction: str,
        output_path: Path,
    ) -> Path:
        if len(candles) < 2:
            raise ChartRenderError("Need at least two candles to render a chart")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.exists():
            output_path.unlink()

        image = Image.new("RGB", (self._width, self._height), (12, 18, 28))
        draw = ImageDraw.Draw(image)

        margin_left = 64
        margin_right = 24
        margin_top = 56
        margin_bottom = 42
        volume_panel_height = 130
        chart_bottom = self._height - margin_bottom - volume_panel_height
        chart_top = margin_top
        chart_height = max(80, chart_bottom - chart_top)
        volume_top = chart_bottom + 18
        volume_bottom = self._height - margin_bottom

        self._draw_title(draw, symbol=symbol, indicator_direction=indicator_direction)
        self._draw_panels(draw, chart_top=chart_top, chart_bottom=chart_bottom, volume_top=volume_top, volume_bottom=volume_bottom, margin_left=margin_left, margin_right=margin_right)
        self._draw_candles(
            draw,
            candles=candles,
            margin_left=margin_left,
            margin_right=margin_right,
            chart_top=chart_top,
            chart_bottom=chart_bottom,
            volume_top=volume_top,
            volume_bottom=volume_bottom,
        )

        image.save(output_path, format="PNG")
        return output_path

    def _draw_title(self, draw: ImageDraw.ImageDraw, *, symbol: str, indicator_direction: str) -> None:
        title = f"{symbol} | 60x1m | signal={indicator_direction.upper()}"
        subtitle = "vision filter snapshot"
        draw.text((20, 18), title, fill=(236, 242, 248), font=self._font)
        draw.text((20, 34), subtitle, fill=(134, 149, 168), font=self._font)

    def _draw_panels(
        self,
        draw: ImageDraw.ImageDraw,
        *,
        chart_top: int,
        chart_bottom: int,
        volume_top: int,
        volume_bottom: int,
        margin_left: int,
        margin_right: int,
    ) -> None:
        panel_fill = (18, 28, 42)
        border = (45, 63, 88)
        draw.rounded_rectangle(
            (margin_left, chart_top, self._width - margin_right, chart_bottom),
            radius=12,
            fill=panel_fill,
            outline=border,
        )
        draw.rounded_rectangle(
            (margin_left, volume_top, self._width - margin_right, volume_bottom),
            radius=12,
            fill=panel_fill,
            outline=border,
        )
        draw.text((margin_left + 10, volume_top + 8), "Volume", fill=(170, 182, 198), font=self._font)

    def _draw_candles(
        self,
        draw: ImageDraw.ImageDraw,
        *,
        candles: list[list[float]],
        margin_left: int,
        margin_right: int,
        chart_top: int,
        chart_bottom: int,
        volume_top: int,
        volume_bottom: int,
    ) -> None:
        highs = [float(item[2]) for item in candles]
        lows = [float(item[3]) for item in candles]
        volumes = [float(item[5]) for item in candles]
        high_max = max(highs)
        low_min = min(lows)
        price_span = max(high_max - low_min, 1e-9)
        volume_max = max(max(volumes), 1.0)
        chart_width = (self._width - margin_left - margin_right) - 12
        candle_slot = chart_width / float(len(candles))
        candle_body_width = max(3, int(candle_slot * 0.58))

        def price_to_y(value: float) -> float:
            ratio = (float(value) - low_min) / price_span
            return chart_bottom - (ratio * (chart_bottom - chart_top - 10)) - 5

        def volume_to_y(value: float) -> float:
            ratio = float(value) / volume_max
            return volume_bottom - (ratio * (volume_bottom - volume_top - 22)) - 6

        grid_color = (31, 44, 66)
        for step in range(1, 4):
            y = chart_top + int((chart_bottom - chart_top) * (step / 4.0))
            draw.line((margin_left + 8, y, self._width - margin_right - 8, y), fill=grid_color, width=1)

        for idx, candle in enumerate(candles):
            open_price = float(candle[1])
            high_price = float(candle[2])
            low_price = float(candle[3])
            close_price = float(candle[4])
            volume = float(candle[5])

            center_x = margin_left + 6 + (idx * candle_slot) + (candle_slot / 2.0)
            wick_top = price_to_y(high_price)
            wick_bottom = price_to_y(low_price)
            body_top = price_to_y(max(open_price, close_price))
            body_bottom = price_to_y(min(open_price, close_price))
            color = (32, 201, 151) if close_price >= open_price else (255, 99, 99)

            draw.line((center_x, wick_top, center_x, wick_bottom), fill=color, width=2)
            left_x = center_x - (candle_body_width / 2.0)
            right_x = center_x + (candle_body_width / 2.0)
            body_y0 = min(body_top, body_bottom)
            body_y1 = max(body_top, body_bottom)
            if abs(body_y1 - body_y0) < 2:
                draw.line((left_x, body_y1, right_x, body_y1), fill=color, width=3)
            else:
                draw.rectangle((left_x, body_y0, right_x, body_y1), fill=color, outline=color)

            volume_y = volume_to_y(volume)
            volume_base = volume_bottom - 8
            volume_y0 = min(volume_y, volume_base)
            volume_y1 = max(volume_y, volume_base)
            draw.rectangle(
                (left_x, volume_y0, right_x, volume_y1),
                fill=(*color[:3],),
                outline=color,
            )

        last_center_x = margin_left + 6 + ((len(candles) - 1) * candle_slot) + (candle_slot / 2.0)
        draw.ellipse(
            (last_center_x - 6, chart_top + 8, last_center_x + 6, chart_top + 20),
            fill=(255, 211, 105),
            outline=(255, 233, 153),
        )

