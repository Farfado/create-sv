import re
with open('discord_bot.py', 'r', encoding='utf-8', errors='replace') as f:
    content = f.read()

old = 'self._bot.event(self._on_ready)'
new = '            @self._bot.event\n            async def on_ready():\n                await self._on_ready()'

if old in content:
    new_content = content.replace(old, new, 1)
    with open('discord_bot.py', 'w', encoding='utf-8') as f:
        f.write(new_content)
    print('Replaced successfully')
else:
    print('Pattern not found')
    idx = content.find(old)
    if idx >= 0:
        print(f'Found at position {idx}: {repr(content[idx:idx+50])}')
