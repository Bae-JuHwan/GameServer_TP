#include "key_press_edges.h"
#include <iostream>
#include <stdexcept>

void require(bool value) { if (!value) throw std::runtime_error("key press regression"); }

int main()
{
    enum { Attack, Map, Chat, Count };
    KeyPressEdges<Count> keys;
    int attacks = 0, teleports = 0;
    bool chat = false;

    // Reported failure: no KeyPressed event, although real-time key state works.
    if (keys.NeedsEvent(Attack, true, false, true)) ++attacks;
    if (keys.NeedsEvent(Map, true, false, true)) ++teleports;
    require(attacks == 1 && teleports == 1);
    for (int frame = 0; frame < 20; ++frame) {
        if (keys.NeedsEvent(Attack, true, false, true)) ++attacks;
        if (keys.NeedsEvent(Map, true, false, true)) ++teleports;
    }
    require(attacks == 1 && teleports == 1); // held keys do not flood actions

    // A delayed real event must not execute the recovered command again.
    require(!keys.AcceptEvent(Attack));
    require(!keys.NeedsEvent(Attack, true, true, true));
    keys.NeedsEvent(Attack, false, false, true);
    require(keys.AcceptEvent(Attack));
    ++attacks;
    require(!keys.NeedsEvent(Attack, true, true, true));
    require(attacks == 2);

    // Normal event + physical state must toggle chat once, not open then close.
    if (keys.AcceptEvent(Chat)) chat = !chat;
    if (keys.NeedsEvent(Chat, true, true, true)) chat = !chat;
    require(chat);
    keys.NeedsEvent(Chat, false, false, true);
    if (keys.NeedsEvent(Chat, true, false, true)) chat = !chat;
    require(!chat);

    // Background input and a held key on focus return must not teleport.
    keys.NeedsEvent(Map, false, false, false);
    require(!keys.NeedsEvent(Map, true, false, false));
    require(!keys.NeedsEvent(Map, true, false, true));
    keys.NeedsEvent(Map, false, false, true);
    if (keys.NeedsEvent(Map, true, false, true)) ++teleports;
    require(teleports == 2);
    std::cout << "PASS missing/delayed key events, hold, chat deduplication, focus\n";
}
