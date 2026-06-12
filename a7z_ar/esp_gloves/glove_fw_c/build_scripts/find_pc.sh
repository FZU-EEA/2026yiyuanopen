#!/bin/bash
# Map a trap PC to the containing function using the linker map + nm.
PC=${1:-0x1c088}
NM=~/ecr6600/tool/nds32le-elf-mculib-v3s/bin/nds32le-elf-nm
ELF=~/ecr6600/build/standalone/standalone.elf
$NM -n "$ELF" | awk -v pc=$(printf '%d' "$PC") '
  { addr = strtonum("0x" $1) }
  addr <= pc { last = $0 }
  addr >  pc && !done { print "  " last; print "> " $0; done = 1 }
  END { if (!done) print "  " last }
'
