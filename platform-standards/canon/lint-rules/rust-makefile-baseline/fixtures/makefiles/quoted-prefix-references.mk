WHITAKER ?= whitaker
RUST_FLAGS ?= -D warnings
STANDARD_RUSTFLAGS := -Zthreads=8$(if $(filter Linux,$(BUILD_HOST_OS)), -Clink-arg=-fuse-ld=mold)
DEV_RUST_FLAGS ?= $(RUST_FLAGS) $(STANDARD_RUSTFLAGS)
TOOL_VERSION := $(shell sed -n '1p' VERSION)
TOOL_BIN = $(HOME)/.local/$(TOOL_VERSION)/bin
export PATH := $(TOOL_BIN):$(PATH)

.PHONY: build test lint

build:
	cargo build --all-targets

test:
	cargo nextest run

lint:
	cargo clippy --all-targets -- -D warnings
	PATH="$(TOOL_BIN):$(PATH)" RUSTFLAGS="$${RUSTFLAGS:+$$RUSTFLAGS }$(DEV_RUST_FLAGS)" $(WHITAKER) --all
