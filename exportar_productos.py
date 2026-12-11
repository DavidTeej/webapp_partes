"""Genera el listado de productos completo; no publica ni altera la base."""
from pathlib import Path
import argparse,sqlite3,sys
ROOT=Path(__file__).resolve().parent
sys.path[:0] = [str(ROOT), str(ROOT / '.deps')]
from visor.productos import exportar_productos

def main():
    parser=argparse.ArgumentParser(description='Crea un Excel de productos, con todos los códigos y los campos vacíos conservados.')
    parser.add_argument('--base',type=Path);parser.add_argument('--salida',type=Path)
    args=parser.parse_args()
    bases=list(ROOT.glob('unificado/*/partes.sqlite'))+list(ROOT.glob('actualizaciones/preparadas/*/catalogo.sqlite'))
    if (ROOT/'base/catalogo.sqlite').exists():bases.append(ROOT/'base/catalogo.sqlite')
    if not args.base and not bases:raise SystemExit('Primero prepará la base con el Notebook.')
    base=(args.base or max(bases,key=lambda p:p.stat().st_mtime)).resolve()
    con=sqlite3.connect(base.as_uri()+'?mode=ro',uri=True)
    try:exportar_productos(con,args.salida or base.with_name('productos_completo.xlsx'))
    finally:con.close()

if __name__=='__main__':main()
