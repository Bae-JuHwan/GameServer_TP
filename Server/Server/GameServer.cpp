#include <iostream>
#include <thread>
#include <cstring>
#include "load_test_metrics.h"
#include "server_types.h"

#include "database.h"
#include "monster_ai.h"
#include "monster_spawner.h"
#include "npc_spawner.h"
#include "potion_spawner.h"
#include "protocol_2026.h"
#include "server_network.h"
#include "server_platform.h"

#pragma comment(lib, "ws2_32.lib")

int main(int argc, char** argv)
{
	SetConsoleOutputCP(CP_UTF8);
    if (argc > 1) {
        if ((argc != 3 && argc != 4) || std::strcmp(argv[1], "--load-test") != 0 ||
            (argc == 4 && std::strcmp(argv[3], "--sync-send") != 0)) {
            std::cerr << "Usage: Server.exe [--load-test metrics.csv [--sync-send]]\n";
            return 2;
        }
        LoadTestMode() = true;
        LoadTestSynchronousSend() = argc == 4;
        MoveMetrics().open(argv[2]);
        if (!MoveMetrics()) return 2;
        MoveMetrics() << "epoch_ms,player_id,total_ms,lock_wait_ms,locked_ms,accepted,broadcast_ms,visibility_ms" << std::endl;
    }

	WSADATA wsaData{};
	if (WSAStartup(MAKEWORD(2, 2), &wsaData) != 0) {
		std::cerr << "WSAStartup failed\n";
		return 1;
	}

	SOCKET listenSocket = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
	if (listenSocket == INVALID_SOCKET) {
		std::cerr << "socket failed\n";
		WSACleanup();
		return 1;
	}

	sockaddr_in serverAddress{};
	serverAddress.sin_family = AF_INET;
	serverAddress.sin_addr.s_addr = htonl(LoadTestMode() ? INADDR_LOOPBACK : INADDR_ANY);
	serverAddress.sin_port = htons(PORT);

	if (bind(listenSocket, reinterpret_cast<sockaddr*>(&serverAddress), sizeof(serverAddress)) == SOCKET_ERROR) {
		std::cerr << "bind failed. port=" << PORT << '\n';
		closesocket(listenSocket);
		WSACleanup();
		return 1;
	}

	if (listen(listenSocket, SOMAXCONN) == SOCKET_ERROR) {
		std::cerr << "listen failed\n";
		closesocket(listenSocket);
		WSACleanup();
		return 1;
	}

	std::cout << "Server listening on port " << PORT << '\n';
	if (!LoadTestMode()) { g_db.connect(); }
	LoadMonsterSpawnScript({
		"../../Asset/monster_spawns.lua",
		"../../../Asset/monster_spawns.lua",
		"Asset/monster_spawns.lua",
		"../Asset/monster_spawns.lua"
	});
	SpawnPotions();
	SpawnTownNpcs();
	std::thread(MonsterAiLoop).detach();
    std::cout << "READY load_test=" << LoadTestMode()
        << " sender=" << ((LoadTestMode() && LoadTestSynchronousSend()) ? "sync" : "queued")
        << " database=" << (LoadTestMode() ? "disabled_for_load_test" : (g_db.is_connected() ? "connected" : "unavailable"))
        << " monsters=" << monsters.size()
        << " potions=" << potions.size() << " npcs=" << npcs.size() << std::endl;

	int nextPlayerId = 1;
	while (true) {
		SOCKET clientSocket = accept(listenSocket, nullptr, nullptr);
		if (clientSocket == INVALID_SOCKET) {
			std::cerr << "accept failed\n";
			continue;
		}

		std::thread(HandleClient, clientSocket, nextPlayerId++).detach();
	}

	closesocket(listenSocket);
	WSACleanup();
	return 0;
}
