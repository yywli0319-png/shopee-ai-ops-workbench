#!/bin/zsh
cd -- "${0:A:h}" || exit 1
./后台启动工作台.command || exit 1
if [[ "${1:-}" != "--no-open" ]]; then
  open 'http://127.0.0.1:18764/'
fi
