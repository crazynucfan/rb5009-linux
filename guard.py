from pathlib import Path
p=Path('drivers/mtd/nand/raw/marvell_nand.c')
s=p.read_text()
start=s.index('static int marvell_nfc_exec_op(')
i=s.index('\n\tif (!check_only)',start)
s=s[:i]+'''
	unsigned int idx;

	for (idx = 0; idx < op->ninstrs; idx++) {
		const struct nand_op_instr *instr = &op->instrs[idx];

		if (instr->type == NAND_OP_DATA_OUT_INSTR)
			return -EROFS;
		if (instr->type != NAND_OP_CMD_INSTR)
			continue;
		switch (instr->ctx.cmd.opcode) {
		case NAND_CMD_READ0:
		case NAND_CMD_READSTART:
		case NAND_CMD_RNDOUT:
		case NAND_CMD_RNDOUTSTART:
		case NAND_CMD_READOOB:
		case NAND_CMD_READID:
		case NAND_CMD_STATUS:
		case NAND_CMD_PARAM:
		case NAND_CMD_GET_FEATURES:
		case NAND_CMD_RESET:
			break;
		default:
			return -EROFS;
		}
	}
'''+s[i:]
# Prevent ECC page writes (including internal bad-block table creation)
# even on the driver's accelerated path, which can bypass exec_op.
for name in ['marvell_nfc_hw_ecc_hmg_write_page','marvell_nfc_hw_ecc_bch_write_page']:
    start=s.index('static int '+name+'(')
    i=s.index('{',start)+1
    s=s[:i]+'\n\treturn -EROFS;\n'+s[i:]
p.write_text(s)
