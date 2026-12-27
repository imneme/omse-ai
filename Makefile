# omse-ai: `make` builds the headless core that speccy.py loads with ctypes, and `make next` the Spectrum Next's, which
# next.py loads. (Each builds its own when it's missing or older than the source.) They're two libraries because they
# have two licences: see README.md, "Licences".
# Needs a C++20 compiler; CXX=clang++ or CXX=g++ to choose one.
CXXFLAGS = -O3 -std=c++20 -Wall -fPIC

ifeq ($(shell uname -s),Darwin)
SO = dylib
SHARED = -dynamiclib
else
SO = so
SHARED = -shared
endif
LIB = lib/libzxcore.$(SO)
NEXT = lib/libnextcore.$(SO)

# every source each is made from, as the Python sides' rebuild checks count them, so they and make agree on what's stale
SHARED_SRCS := $(filter-out src/zxcore.cpp,$(wildcard src/*.cpp src/*.h src/*.inc))
SRCS := src/zxcore.cpp $(SHARED_SRCS)
NEXT_SRCS := $(wildcard src/next/*.cpp src/next/*.h src/next/*.inc) $(SHARED_SRCS)

zx: $(LIB)
next: $(NEXT)
all: zx next

$(LIB): $(SRCS)
	@mkdir -p lib
	$(CXX) $(CXXFLAGS) $(SHARED) -o $@ src/zxcore.cpp

$(NEXT): $(NEXT_SRCS)
	@mkdir -p lib && rm -f lib/quick
	$(CXX) $(CXXFLAGS) $(SHARED) -o $@ src/next/nextcore.cpp

# A quicker build of the Next's, for real time (docs/next/quick.md): clang compiles it once to watch itself work
# (tools/train.py), and again knowing which way each question usually goes. Clang only. Nothing else about it differs;
# `make -B next` goes back to the plain one.
PROFDATA ?= $(shell xcrun -f llvm-profdata 2>/dev/null || echo llvm-profdata)
PYTHON ?= python3
# (the C++ compiler, if it's clang, as on a Mac; and if not, clang++)
CLANG ?= $(shell $(CXX) --version 2>/dev/null | grep -q clang && echo $(CXX) || echo clang++)
quick: $(NEXT_SRCS)
	@mkdir -p lib
	@$(CLANG) --version >/dev/null 2>&1 && $(PROFDATA) --version >/dev/null 2>&1 || { \
	  echo 'make quick needs clang and llvm-profdata (on Debian or Ubuntu: sudo apt install clang llvm).'; exit 1; }
	$(CLANG) $(CXXFLAGS) -fprofile-instr-generate $(SHARED) -o $(NEXT) src/next/nextcore.cpp
	LLVM_PROFILE_FILE=lib/train.profraw $(PYTHON) tools/train.py
	$(PROFDATA) merge -o lib/train.profdata lib/train.profraw
	$(CLANG) $(CXXFLAGS) -fprofile-instr-use=lib/train.profdata $(SHARED) -o $(NEXT) src/next/nextcore.cpp
	rm -f lib/train.profraw lib/train.profdata
	touch lib/quick

test:
	./tests/run.sh

clean:
	rm -rf lib

.PHONY: zx next all quick test clean
