// Test-only replacement for database.cpp. Never link this into a game build.
#ifndef RPG_TEST_DATABASE_FIXTURE
#error This database fixture is only for isolated integration tests.
#endif
#include "database.h"
#include <atomic>
#include <iostream>
#include <mutex>
#include <unordered_map>

namespace {
    std::atomic<bool> connected{false};
    std::mutex mutex;
    struct SavedPlayer {
        short x, y;
        int hp, maxHp, attack;
        unsigned long long exp;
        unsigned char level;
        bool skill, dash;
    };
    std::unordered_map<std::string, SavedPlayer> records{
        {"persisted_fixture", {805, 850, 200, 200, 20, 350, 17, true, true}}
    };
}

PlayerDatabase g_db;
bool PlayerDatabase::connect()
{
    connected = true;
    std::cout << "RPG_TEST_DATABASE_FIXTURE: in-memory only; no SQL connections" << std::endl;
    return true;
}
void PlayerDatabase::disconnect() { connected = false; }
bool PlayerDatabase::is_connected() const { return connected; }
bool PlayerDatabase::load_player(const char* name, ClientState& player)
{
    std::lock_guard<std::mutex> lock(mutex);
    const auto found = records.find(name);
    if (!connected || found == records.end()) return false;
    const auto& saved = found->second;
    player.x = saved.x;
    player.y = saved.y;
    player.hp = saved.hp;
    player.maxHp = saved.maxHp;
    player.attackDamage = saved.attack;
    player.exp = saved.exp;
    player.level = saved.level;
    player.hasBeginnerSkill = saved.skill;
    player.hasDash = saved.dash;
    return true;
}
bool PlayerDatabase::save_player(const ClientState& player)
{
    std::lock_guard<std::mutex> lock(mutex);
    if (!connected || player.name.empty()) return false;
    records[player.name] = {player.x, player.y, player.hp, player.maxHp,
        player.attackDamage, player.exp, player.level, player.hasBeginnerSkill, player.hasDash};
    return true;
}
