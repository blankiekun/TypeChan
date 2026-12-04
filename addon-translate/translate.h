#pragma once

#include <memory>
#include <string>
#include <string_view>
#include <vector>
#include <fcitx-config/configuration.h>
#include <fcitx-config/iniparser.h>
#include <fcitx-config/option.h>
#include <fcitx-utils/handlertable.h>
#include <fcitx-utils/inputbuffer.h>
#include <fcitx-utils/key.h>
#include <fcitx/addoninstance.h>
#include <fcitx/event.h>
#include <fcitx/inputcontext.h>
#include <fcitx/instance.h>
#include <fcitx/tempmode.h>
#include <fcitx/text.h>
#include "commandrunner.h"

// typechan/translate.py reads and writes the same file.
FCITX_CONFIGURATION(
    TranslateConfig,
    fcitx::Option<std::vector<std::string>> command{
        this, "Command",
        "Command and its arguments, one per line (empty: off). Your text goes "
        "wherever this command sends it"};
    fcitx::Option<int, fcitx::IntConstrain> timeout{
        this, "Timeout", "Timeout in seconds", 30, fcitx::IntConstrain(1, 120)};
    fcitx::KeyListOption hotkey{
        this,
        "Hotkey",
        "Hotkey",
        {fcitx::Key("Control+Alt+J")},
        fcitx::KeyListConstrain(fcitx::KeyConstrainFlag::AllowModifierLess)};
    fcitx::Option<std::vector<std::string>> rewriteCommand{
        this, "RewriteCommand",
        "Rewrite: command and its arguments, one per line (empty: off). Your "
        "text goes wherever this command sends it"};
    fcitx::KeyListOption rewriteHotkey{
        this,
        "RewriteHotkey",
        "Rewrite: hotkey",
        {fcitx::Key("Control+Alt+R")},
        fcitx::KeyListConstrain(fcitx::KeyConstrainFlag::AllowModifierLess)};);

// Each input context has its own, so a result can only reach the one that
// asked, and destroying the context kills its command.
struct TranslateState {
    TranslateState() { buffer.setMaxSize(500); }

    struct Result {
        std::string text;
        std::string note;
    };

    fcitx::InputBuffer buffer;
    std::vector<Result> results;
    int cursor = 0; // in the candidate list
    // Rewriting only: the user's sentence, and what the program showed of it.
    bool rewrite = false;
    std::string source;
    bool fromPreedit = false;
    fcitx::Text clientPreedit;
    std::string error;
    CommandRunner runner;
    CommandRunner selectionReader;
};

class Translate final : public fcitx::AddonInstance,
                        public fcitx::SimpleTempMode<TranslateState> {
public:
    Translate(fcitx::Instance *instance);

    const fcitx::Configuration *getConfig() const override { return &config_; }
    void setConfig(const fcitx::RawConfig &config) override;
    void reloadConfig() override;

    void select(fcitx::InputContext *ic, int index);

private:
    bool triggerTempMode(const fcitx::KeyEvent &event) override;
    bool keyEvent(const fcitx::KeyEvent &event) override;
    void reset(fcitx::InputContext *ic) override;
    std::string_view name() const override { return "typechanTranslateState"; }

    void run(fcitx::InputContext *ic);
    void start(fcitx::InputContext *ic, const std::vector<std::string> &command,
               std::string input);
    void rewrite(fcitx::InputContext *ic, const std::string &task);
    void takeSource(fcitx::InputContext *ic);
    void setSource(fcitx::InputContext *ic, std::string text);
    void takeSelection(fcitx::InputContext *ic, const std::string &text);
    void commit(fcitx::InputContext *ic, int index);
    int candidates(fcitx::InputContext *ic);
    void finished(fcitx::InputContext *ic, const CommandRunner::Result &result);
    void updateUI(fcitx::InputContext *ic);

    fcitx::Instance *instance_;
    TranslateConfig config_;
    std::unique_ptr<fcitx::HandlerTableEntry<fcitx::EventHandler>> watcher_,
        hotkeyWatcher_;
};
