#pragma once

#include <array>
#include <cstddef>

// Recover a missing key-down event from the same real-time key state used by
// movement. An observed event wins, so one press cannot execute twice.
template <std::size_t KeyCount>
class KeyPressEdges {
    std::array<bool, KeyCount> previous{};
    std::array<bool, KeyCount> recovered{};
public:
    bool AcceptEvent(std::size_t key)
    {
        if (!recovered[key]) return true;
        recovered[key] = false;
        return false; // the delayed event belongs to the press already recovered
    }
    bool NeedsEvent(std::size_t key, bool down, bool eventSeen, bool focused)
    {
        const bool missingPress = focused && down && !previous[key] && !eventSeen;
        // Track even while unfocused; returning to a held key is not a new press.
        previous[key] = down;
        if (!down) recovered[key] = false;
        if (missingPress) recovered[key] = true;
        return missingPress;
    }
};
