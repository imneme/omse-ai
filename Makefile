# omse-ai: `make` builds the headless core that speccy.py loads with ctypes.
# (speccy.py runs this itself when the library is missing or older than src/.)
# Needs a C++20 compiler; CXX=clang++ or CXX=g++ to choose one.
CXXFLAGS = -O3 -std=c++20 -Wall -fPIC

ifeq ($(shell uname -s),Darwin)
LIB = lib/libzxcore.dylib
SHARED = -dynamiclib
else
LIB = lib/libzxcore.so
SHARED = -shared
endif

# every source in src/, as next.py's rebuild check counts them, so make and next.py agree on what's stale
SRCS := $(wildcard src/*.cpp src/*.h src/*.inc)

$(LIB): $(SRCS)
	@mkdir -p lib && rm -f lib/quick
	$(CXX) $(CXXFLAGS) $(SHARED) -o $@ src/zxcore.cpp src/nextcore.cpp

# A quicker build of the same source, for a Next in real time (docs/next/quick.md): clang compiles it once to watch
# itself work (tools/train.py), and again knowing which way each question usually goes. Clang only. Nothing else about
# it differs; `make -B` goes back to the plain one.
PROFDATA ?= $(shell xcrun -f llvm-profdata 2>/dev/null || echo llvm-profdata)
PYTHON ?= python3
quick: $(SRCS)
	@mkdir -p lib
	$(CXX) $(CXXFLAGS) -fprofile-instr-generate $(SHARED) -o $(LIB) src/zxcore.cpp src/nextcore.cpp
	LLVM_PROFILE_FILE=lib/train.profraw $(PYTHON) tools/train.py
	$(PROFDATA) merge -o lib/train.profdata lib/train.profraw
	$(CXX) $(CXXFLAGS) -fprofile-instr-use=lib/train.profdata $(SHARED) -o $(LIB) src/zxcore.cpp src/nextcore.cpp
	rm -f lib/train.profraw lib/train.profdata
	touch lib/quick

test: $(LIB)
	./tests/run.sh

clean:
	rm -rf lib

.PHONY: test clean quick
