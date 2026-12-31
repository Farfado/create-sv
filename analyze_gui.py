import re
with open('gui.py', encoding='utf-8') as f:
    content = f.read()

# Show all lines containing key problem tokens
for i, line in enumerate(content.split('\n'), 1):
    if any(t in line for t in ['bot_proc', '_cerrar_bot_bloqueante', '_vigilar_bot', 'BOT_RUNTIME_PATH', '_escribir_estado_runtime', 'estado_runtime.json', 'bot_runtime.json']):
        print(f'{i}: {line}')
