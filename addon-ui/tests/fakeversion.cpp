/*
 * SPDX-FileCopyrightText: 2026 TypeChan contributors
 *
 * SPDX-License-Identifier: LGPL-2.1-or-later
 */
// Preloaded by e2e.py: pretends that Fcitx 5 was updated after the addon was
// built.
#include <fcitx/instance.h>

const char *fcitx::Instance::version() { return "5.999.0"; }
