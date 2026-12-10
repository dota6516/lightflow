.DEFAULT_GOAL := help

SYSTEM_PYTHON ?= python3
PYTHON ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,$(SYSTEM_PYTHON))
export PYTHON

.PHONY: help setup test sync-upstream sync-upstream-continue sync-upstream-abort

help:
	@printf '%s\n' \
	  'make setup                     初始化 .venv 并安装项目和测试依赖' \
	  'make test                      运行项目测试' \
	  'make sync-upstream             快进上游镜像并变基定制分支' \
	  'make sync-upstream-continue    解决冲突并暂存后继续变基' \
	  'make sync-upstream-abort       放弃正在进行的同步变基' \
	  '可选变量：RUN_TESTS=0、DRY_RUN_MANIFEST=路径、PYTHON=解释器'

setup:
	"$(SYSTEM_PYTHON)" -m venv .venv
	.venv/bin/python -m pip install -e '.[dev]'

test:
	@"$(PYTHON)" -c 'import importlib.util, sys; sys.exit(importlib.util.find_spec("pytest") is None)' || \
	  { printf '%s\n' '当前 Python 未安装 pytest，请先运行 make setup。' >&2; exit 1; }
	"$(PYTHON)" -m pytest -q tests/

sync-upstream:
	bash scripts/sync_upstream.sh

sync-upstream-continue:
	bash scripts/sync_upstream.sh --continue

sync-upstream-abort:
	bash scripts/sync_upstream.sh --abort
