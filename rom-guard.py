"""Mark the entire diagnostic NAND device as ROM and reject accelerated writes."""
from pathlib import Path

path = Path('drivers/mtd/nand/raw/marvell_nand.c')
source = path.read_text()
start = source.index('static int marvell_nand_attach_chip(')
pos = source.index('\n\tif (pdata && pdata->flash_bbt)', start)
source = source[:pos] + '\n\tchip->options |= NAND_ROM;\n' + source[pos:]
for name in ('marvell_nfc_hw_ecc_hmg_do_write_page', 'marvell_nfc_hw_ecc_hmg_write_page_raw',
             'marvell_nfc_hw_ecc_hmg_write_oob_raw', 'marvell_nfc_hw_ecc_bch_write_page_raw',
             'marvell_nfc_hw_ecc_bch_write_oob_raw', 'marvell_nfc_hw_ecc_bch_write_oob'):
    start = source.index('static int ' + name + '(')
    pos = source.index('{', start) + 1
    source = source[:pos] + '\n\treturn -EROFS;\n' + source[pos:]
path.write_text(source)
