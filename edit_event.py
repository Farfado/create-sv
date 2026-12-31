from pathlib import Path

f = Path('discord_bot.py')
c = f.read_text(encoding='utf-8')

# Find and replace: self._bot.event(self._on_ready) 
# We'll replace the line that has this pattern
old = '            self._bot.event(self._on_ready)'
new = '''@self._bot.event
async def on_ready():
    await self._on_ready()'''

if old in c:
    c = c.replace(old, new, 1)
    f.write_text(c, encoding='utf-8')
    print('Replaced successfully')
else:
    print('Pattern not found')
    # Let's try to find it
    idx = c.find('self._bot.event')
    if idx >= 0:
        print(f'Found at index {idx}: {c[idx:idx+50]}')
else:
    print('Exact old text not found')
