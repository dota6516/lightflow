.DEFAULT_GOAL := help

PYTHON ?= python3
export PYTHON

.PHONY: help test sync-upstream sync-upstream-continue sync-upstream-abort

help:
	@printf '%s\n' \
	  'make test                      运行项目测试' \
	  'make sync-upstream             快进上游镜像并变基定制分支' \
	  'make sync-upstream-continue    解决冲突并暂存后继续变基' \
	  'make sync-upstream-abort       放弃正在进行的同步变基' \
	  '可选变量：RUN_TESTS=0、DRY_RUN_MANIFEST=路径、PYTHON=解释器'

test:
	$(PYTHON) -m pytest -q tests/

sync-upstream:
	bash scripts/sync_upstream.sh

sync-upstream-continue:
	bash scripts/sync_upstream.sh --continue

sync-upstream-abort:
	bash scripts/sync_upstream.sh --abort
