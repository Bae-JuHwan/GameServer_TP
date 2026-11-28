#include "packet_utils.h"
#include "load_test_metrics.h"
#include <array>
#include <chrono>
#include <iostream>
#include <stdexcept>
#include <thread>
#include <vector>

void require(bool condition) { if (!condition) throw std::runtime_error("sender test failed"); }
struct Pair {
    SOCKET peer, server;
    Pair() {
        SOCKET listener = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        sockaddr_in address{};
        address.sin_family = AF_INET;
        address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        require(bind(listener, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0);
        int length = sizeof(address);
        getsockname(listener, reinterpret_cast<sockaddr*>(&address), &length);
        require(listen(listener, 1) == 0);
        peer = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        require(connect(peer, reinterpret_cast<sockaddr*>(&address), sizeof(address)) == 0);
        server = accept(listener, nullptr, nullptr);
        closesocket(listener);
        DWORD timeout = 5000;
        setsockopt(peer, SOL_SOCKET, SO_RCVTIMEO, reinterpret_cast<char*>(&timeout), sizeof(timeout));
        StartClientSender(server);
    }
    ~Pair() { StopClientSender(server); closesocket(server); closesocket(peer); }
};
int main() {
    WSADATA data{};
    require(WSAStartup(MAKEWORD(2, 2), &data) == 0);
    // Explicit benchmark baseline still uses the original blocking sender.
    LoadTestMode() = true;
    LoadTestSynchronousSend() = true;
    {
        Pair pair;
        std::array<int, 4> frame{16, 0, 42, 42}, received{};
        require(SendAll(pair.server, frame.data(), sizeof(frame)));
        int offset = 0;
        while (offset < sizeof(received)) {
            int count = recv(pair.peer, reinterpret_cast<char*>(received.data()) + offset, sizeof(received) - offset, 0);
            require(count > 0);
            offset += count;
        }
        require(frame == received);
    }
    // Exercise production defaults, including bounded queues and cleanup.
    LoadTestMode() = false;
    LoadTestSynchronousSend() = false;
    {
        Pair pair;
        std::vector<std::thread> producers;
        for (int p = 0; p < 4; ++p) producers.emplace_back([&, p] {
            for (int i = 0; i < 1000; ++i) {
                std::array<int, 4> frame{16, p, i, p ^ i};
                require(SendAll(pair.server, frame.data(), sizeof(frame)));
            }
        });
        std::array<int, 4> next{};
        for (int i = 0; i < 4000; ++i) {
            std::array<int, 4> frame{};
            int offset = 0;
            while (offset < sizeof(frame)) {
                int count = recv(pair.peer, reinterpret_cast<char*>(frame.data()) + offset, sizeof(frame) - offset, 0);
                require(count > 0);
                offset += count;
            }
            require(frame[0] == 16 && frame[1] >= 0 && frame[1] < 4);
            require(frame[2] == next[frame[1]]++ && frame[3] == (frame[1] ^ frame[2]));
        }
        for (auto& thread : producers) thread.join();
    }
    {
        Pair pair;
        std::vector<char> tooLarge(1024 * 1024 + 1);
        require(!SendAll(pair.server, tooLarge.data(), static_cast<int>(tooLarge.size())));
        require(!SendAll(pair.server, tooLarge.data(), 1));
    }
    {
        Pair pair;
        int size = 1024;
        setsockopt(pair.server, SOL_SOCKET, SO_SNDBUF, reinterpret_cast<char*>(&size), sizeof(size));
        std::vector<char> bytes(1024 * 1024);
        require(SendAll(pair.server, bytes.data(), static_cast<int>(bytes.size())));
        std::this_thread::sleep_for(std::chrono::milliseconds(50));
        auto start = std::chrono::steady_clock::now();
        StopClientSender(pair.server);
        require(std::chrono::steady_clock::now() - start < std::chrono::seconds(2));
    }
    WSACleanup();
    std::cout << "PASS sync baseline, production queued send/order, queue overflow, stalled writer shutdown\n";
}
