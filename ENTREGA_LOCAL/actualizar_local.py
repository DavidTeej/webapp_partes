from pathlib import Path
from actualizaciones.preparar_catalogo import preparar
root=Path(__file__).resolve().parent
excel=[p for p in (root/'actualizaciones/entrada').glob('*.xlsx') if not p.name.startswith('~$')]
if len(excel)!=1:raise SystemExit('Deja exactamente un Excel en actualizaciones/entrada y vuelve a ejecutar.')
bases=list(root.glob('actualizaciones/preparadas/*/catalogo.sqlite'))+[root/'base/catalogo.sqlite']
preparar(max(bases,key=lambda p:p.stat().st_mtime),excel[0])
