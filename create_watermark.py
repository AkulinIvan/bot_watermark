# create_watermark.py
from PIL import Image, ImageDraw, ImageFont

def create_test_watermark():
    """Создает тестовый PNG водяной знак"""
    size = (400, 100)
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # Рисуем полупрозрачный фон
    draw.rectangle([(0, 0), size], fill=(255, 255, 255, 128))
    
    # Добавляем текст
    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 36)
    except:
        font = ImageFont.load_default()
    
    draw.text((50, 30), "WATERMARK", fill=(0, 0, 0, 255), font=font)
    
    # Сохраняем
    img.save("watermarks/watermark_default.png")
    img.save("watermarks/watermark_copyright.png")
    print("✓ Test watermarks created in watermarks/ folder")

if __name__ == "__main__":
    create_test_watermark()