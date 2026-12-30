CXX ?= g++
CXXFLAGS ?= -O3 -Wall -Wextra -Wpedantic -Wshadow
PYTHON ?= /usr/bin/python3

.PHONY: all install run test
all: _spectrum.so

_spectrum.so: core.cpp
	$(CXX) $(CXXFLAGS) -std=c++17 -fPIC -shared -Wl,-z,now,-z,relro -o $@ $< -Wl,-l:libfftw3f.so.3 -pthread

run: all
	$(PYTHON) spectra.py

test: all
	QT_QPA_PLATFORM=offscreen $(PYTHON) -m unittest discover -s tests -v

install: all
	$(PYTHON) install.py
