from pathlib import Path

f = Path('gui.py')
content = f.read_text(encoding='utf-8')

# 1. Replace _servidor_activo_en_bot calls with runner.esta_corriendo()
content = content.replace('self._servidor_activo_en_bot(nombre)', 'self.runner.esta_corriendo()')
content = content.replace('self._servidor_activo_en_bot(estado["nombre"])', 'self.runner.esta_corriendo()')

# 2. Remove the orphan function definition of _servidor_activo_en_bot if still present
import re
content = re.sub(r'\n    def _servidor_activo_en_bot\(self.*?(?=\n    def )', '\n', content, flags=re.DOTALL)

f.write_text(content, encoding='utf-8')
print("OK")
