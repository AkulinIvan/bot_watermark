# params.py
# Файл конфигурации бота для наложения водяных знаков

class Parameters:
    # Токен бота
    bot_token = "f9LHodD0cOIkPDgs3Cvmj72Y4vJHMpceEqfqDNAmIDGiUb2kFmjhfqvxG7HVTtRI8B6y4BUsrXBY-QsVPDrT"
    
    # Администраторы бота
    admin = []
    
    # Директория для хранения данных
    dataDir = "data/"
    
    # Водяные знаки
    watermark = [
        {
            "text": "Край высокой культуры (красный)",
            "path": "kvk_red.png",
            "callback_data": "GPRM",
            "active": True
        },
        {
            "text": "Край высокой культуры (белый)",
            "path": "kvk_white.png",
            "callback_data": "KGBM",
            "active": True
        },
    ]
    
    # Позиции водяного знака (инлайн кнопки)
    inline = [
        [
            {
                "text": '↖️ Левый верхний',
                "callback_data": "LEFT+UP"
            },
            {
                "text": '↗️ Правый верхний',
                "callback_data": "RIGHT+UP"
            }
        ],
        [
            {
                "text": '↙️ Левый нижний',
                "callback_data": "LEFT+DOWN"
            },
            {
                "text": '↘️ Правый нижний',
                "callback_data": "RIGHT+DOWN"
            }
        ],
        [
            {
                "text": '🎯 Центр',
                "callback_data": "CENTER"
            }
        ]
    ]
    
    # Хостнейм для веб-хуков
    hostname = "kvkwm.a124.ru"
    
    # Директория для веб-файлов
    webDir = ""
    
    # Отступы для водяного знака
    margin = {
        "left": 0,        # % от ширины
        "right": 0,       # % от ширины
        "top": 20,        # % от высоты
        "bottom": 20,     # % от высоты
        "min_left": 0,    # минимальный отступ в px
        "min_right": 0,   # минимальный отступ в px
        "min_top": 0,     # минимальный отступ в px
        "min_bottom": 0,  # минимальный отступ в px
    }
    
    # Размеры выходного изображения
    size = {
        "width": 1280,
        "height": 1280,
    }
    
    # Настройки обрезки
    square = True                    # Обрезать до квадрата
    vertical_square = "top"          # Для вертикальных фото: "top" или "center"
    horisontal_square = "center"     # Для горизонтальных фото: "center" или "top"
    
    # Директория для изображений (водяных знаков)
    imageDir = "images/"
    
    # Дополнительные настройки
    max_file_size_mb = 20
    max_image_size = 1920

# Создаем экземпляр для удобного импорта
config = Parameters()