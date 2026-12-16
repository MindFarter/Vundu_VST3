#!/usr/bin/make -f
# Vundu_VST3 sampler plugin. The server copies this folder per pack, writes
# DistrhoPluginInfo.h (the pack's name and ids), then runs:
#   make NAME=<slug> DPF_PATH=<abs path to plugin/dpf> DPF_TARGET_DIR=<out> DPF_BUILD_DIR=<tmp>
# The sounds are not compiled in: the server copies them into each bundle's
# resources folder with a pack.txt, and the plugin streams them from disk.

NAME ?= vundu_pack
DPF_PATH ?= ../dpf

FILES_DSP = VunduSampler.cpp

include $(DPF_PATH)/Makefile.plugins.mk

BUILD_CXX_FLAGS += -pthread
LINK_FLAGS += -pthread

TARGETS += lv2_sep
TARGETS += vst3

all: $(TARGETS)
