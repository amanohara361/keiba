#!/bin/bash
# 伏せた印の記録（blind_marks.py seal / skip）の直後に、実際に回ったモデルの版と effort を記録へ書き足す。
# 値は Claude Code がフックに渡すもの（サブエージェントの中ならそのサブエージェントの値）。
# ほかのコマンドでは何もしない。失敗しても必ず 0 で終わる（予想を止めない）。
input=$(cat)
case "$input" in
  *"[blind-run:"*)
    printf '%s' "$input" | python3 "$CLAUDE_PROJECT_DIR/blind_marks.py" hook 2>/dev/null ;;
esac
exit 0
