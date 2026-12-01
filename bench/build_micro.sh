#!/bin/bash
# Build the synthetic microbenchmark (micro/gen.py) for several N, with every
# variant, so run_bench.py can measure overhead per call as a function of N.
#
# Usage (inside the llvm-dev container, from /workspace/bench):
#   ./build_micro.sh                    # default N = 1 2 4 ... 1024
#   ./build_micro.sh 8 64               # only these N
#   NOCLANG=1 ./build_micro.sh          # skip ltobase/clangcfi (no ld.lld)
#
# Output, one folder per N:
#   micro/out/N<N>/micro_{base,chain,binsearch,trie,ltobase,clangcfi}
#   micro/out/N<N>/cfi_verbose_{chain,binsearch,trie}.txt
#
# Same pipelines as build_lua.sh (our pass) and build_clangcfi.sh (Clang CFI):
#   base      clang -emit-llvm -> clang -O2                 (baseline of our pass)
#   V         clang -emit-llvm -> opt cfi-pass -> [link rt] -> clang -O2
#   ltobase   clang -O2 -flto -fvisibility=hidden           (baseline of Clang CFI)
#   clangcfi  ltobase + -fsanitize=cfi-icall
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
B=${B:-/workspace/llvm-project/build/bin}
PLUGIN=${PLUGIN:-/workspace/cfi-pass/build/lib/CFIPass.so}
CFI_FLAGS=${CFI_FLAGS:-"-fsanitize=cfi-icall -fsanitize-trap=cfi-icall -fno-sanitize-ignorelist"}
NS=${*:-"1 2 4 8 16 32 64 128 256 512 1024"}
OUTROOT=$HERE/micro/out
mkdir -p "$OUTROOT"

# runtime support of binsearch / trie (same sources as for Lua and SQLite)
$B/clang -O2 -Xclang -disable-llvm-passes -emit-llvm -c $HERE/cfi_rt.c      -o $OUTROOT/cfi_rt.bc
$B/clang -O2 -Xclang -disable-llvm-passes -emit-llvm -c $HERE/cfi_rt_trie.c -o $OUTROOT/cfi_rt_trie.bc

# Clang CFI needs LTO -> ld.lld (see build_clangcfi.sh)
LLD=()
if [ -z "$NOCLANG" ]; then
  if   [ -x "$B/ld.lld" ];          then LLD=(-fuse-ld=lld --ld-path="$B/ld.lld")
  elif command -v ld.lld >/dev/null; then LLD=(-fuse-ld=lld)
  else echo "no ld.lld: building without ltobase/clangcfi" >&2; NOCLANG=1
  fi
fi

for N in $NS; do
  D=$OUTROOT/N$N
  mkdir -p "$D"
  python3 $HERE/micro/gen.py $N > $D/micro.c
  $B/clang -O2 -Xclang -disable-llvm-passes -emit-llvm -c $D/micro.c -o $D/micro.bc

  # baseline: same pipeline, without the pass
  $B/clang -O2 $D/micro.bc -o $D/micro_base

  # our pass
  for V in chain binsearch trie; do
    $B/opt -load-pass-plugin=$PLUGIN -passes=cfi-pass -cfi-verbose -cfi-check=$V \
      $D/micro.bc -o $D/micro_$V.pre.bc 2> $D/cfi_verbose_$V.txt
    case $V in
      binsearch) $B/llvm-link $D/micro_$V.pre.bc $OUTROOT/cfi_rt.bc      -o $D/micro_$V.bc ;;
      trie)      $B/llvm-link $D/micro_$V.pre.bc $OUTROOT/cfi_rt_trie.bc -o $D/micro_$V.bc ;;
      *)         cp $D/micro_$V.pre.bc $D/micro_$V.bc ;;
    esac
    $B/clang -O2 $D/micro_$V.bc -o $D/micro_$V
  done

  # Clang's own CFI and its baseline
  if [ -z "$NOCLANG" ]; then
    $B/clang -O2 -flto -fvisibility=hidden "${LLD[@]}"              $D/micro.c -o $D/micro_ltobase
    $B/clang -O2 -flto -fvisibility=hidden "${LLD[@]}" $CFI_FLAGS   $D/micro.c -o $D/micro_clangcfi
  fi

  # quick check: one call site with N targets
  echo "N=$N: $(grep '^SITE' $D/cfi_verbose_chain.txt | tr '\n' ' ')"
done
echo "done: $OUTROOT"
