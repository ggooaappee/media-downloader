from pathlib import Path

from PIL import Image, ImageDraw


def make_icon(output: Path) -> None:
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []

    for size in sizes:
        image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        margin = max(1, size // 16)
        radius = max(4, size // 5)
        draw.rounded_rectangle(
            (margin, margin, size - margin, size - margin),
            radius=radius,
            fill="#2563EB",
        )

        shaft_top = int(size * 0.24)
        shaft_bottom = int(size * 0.57)
        shaft_width = max(2, size // 10)
        center = size // 2
        draw.rectangle(
            (
                center - shaft_width // 2,
                shaft_top,
                center + shaft_width // 2,
                shaft_bottom,
            ),
            fill="white",
        )
        arrow = [
            (int(size * 0.30), int(size * 0.51)),
            (int(size * 0.70), int(size * 0.51)),
            (int(size * 0.50), int(size * 0.76)),
        ]
        draw.polygon(arrow, fill="white")
        baseline_y = int(size * 0.80)
        draw.rounded_rectangle(
            (
                int(size * 0.28),
                baseline_y,
                int(size * 0.72),
                baseline_y + max(2, size // 12),
            ),
            radius=max(1, size // 32),
            fill="white",
        )
        images.append(image)

    output.parent.mkdir(parents=True, exist_ok=True)
    images[-1].save(
        output,
        format="ICO",
        sizes=[(size, size) for size in sizes],
        append_images=images[:-1],
    )


if __name__ == "__main__":
    make_icon(Path("assets/app_icon.ico"))
