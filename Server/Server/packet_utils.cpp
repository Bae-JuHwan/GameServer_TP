#include "packet_utils.h"

#include <algorithm>
#include <cstring>
#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <thread>
#include <unordered_map>
#include <vector>
#include <iostream>
#include "load_test_metrics.h"

namespace {
    bool SendBlocking(SOCKET socket, const void* data, int size)
    {
        const char* bytes = static_cast<const char*>(data);
        int sent = 0;
        while (sent < size) {
            const int result = send(socket, bytes + sent, size - sent, 0);
            if (result <= 0) return false;
            sent += result;
        }
        return true;
    }

    // One ordered TCP writer per session. Producers only copy packets under the
    // short queue lock; a slow recipient cannot hold clientsMutex in send().
    class ClientSender {
        static constexpr size_t MaxQueuedBytes = 1024 * 1024;
        SOCKET socket;
        std::mutex mutex;
        std::condition_variable ready;
        std::deque<std::vector<char>> packets;
        size_t queuedBytes = 0;
        size_t peakBytes = 0;
        unsigned int overflows = 0, sendFailures = 0;
        bool stopping = false;
        std::thread worker;

        void Run()
        {
            while (true) {
                std::vector<char> batch;
                {
                    std::unique_lock<std::mutex> lock(mutex);
                    ready.wait(lock, [&] { return stopping || !packets.empty(); });
                    if (stopping) return;
                    // Batch already queued packets without waiting for more.
                    while (!packets.empty() && batch.size() < 64 * 1024) {
                        const auto& packet = packets.front();
                        batch.insert(batch.end(), packet.begin(), packet.end());
                        queuedBytes -= packet.size();
                        packets.pop_front();
                    }
                }
                if (!SendBlocking(socket, batch.data(), static_cast<int>(batch.size()))) {
                    std::lock_guard<std::mutex> lock(mutex);
                    stopping = true;
                    ++sendFailures;
                    shutdown(socket, SD_BOTH); // wake the owning receiver for cleanup
                    return;
                }
            }
        }
    public:
        explicit ClientSender(SOCKET s) : socket(s), worker([this] { Run(); }) {}
        ~ClientSender() { Stop(); }
        bool Enqueue(const void* data, int size)
        {
            std::lock_guard<std::mutex> lock(mutex);
            if (stopping) return false;
            if (queuedBytes + size > MaxQueuedBytes) {
                ++overflows;
                stopping = true;
                shutdown(socket, SD_BOTH);
                ready.notify_one();
                return false;
            }
            const char* bytes = static_cast<const char*>(data);
            packets.emplace_back(bytes, bytes + size);
            queuedBytes += size;
            peakBytes = std::max(peakBytes, queuedBytes);
            ready.notify_one();
            return true;
        }
        void Stop()
        {
            if (!worker.joinable()) return;
            {
                std::lock_guard<std::mutex> lock(mutex);
                stopping = true;
                shutdown(socket, SD_BOTH); // unblock a writer on a stalled socket
                ready.notify_one();
            }
            if (worker.joinable()) worker.join();
            std::cout << "Sender stopped queue_peak_bytes=" << peakBytes
                << " overflows=" << overflows << " send_failures=" << sendFailures << std::endl;
        }
    };

    std::mutex sendersMutex;
    std::unordered_map<SOCKET, std::shared_ptr<ClientSender>> senders;
}

void StartClientSender(SOCKET socket)
{
    if (LoadTestMode() && LoadTestSynchronousSend()) return;
    auto sender = std::make_shared<ClientSender>(socket);
    std::lock_guard<std::mutex> lock(sendersMutex);
    senders.emplace(socket, std::move(sender));
}

void StopClientSender(SOCKET socket)
{
    std::shared_ptr<ClientSender> sender;
    {
        std::lock_guard<std::mutex> lock(sendersMutex);
        const auto found = senders.find(socket);
        if (found == senders.end()) return;
        sender = found->second;
        senders.erase(found);
    }
    sender->Stop(); // join outside both registry and world locks, before closesocket
}

void CopyText(char* destination, int destinationSize, const std::string& text)
{
	std::memset(destination, 0, destinationSize);
	const int copySize = std::min(destinationSize - 1, static_cast<int>(text.size()));
	std::memcpy(destination, text.c_str(), copySize);
}

std::string PacketText(const char* text, int maxSize)
{
	int size = 0;
	while (size < maxSize && text[size] != '\0') {
		++size;
	}

	return std::string(text, size);
}

bool SendAll(SOCKET socket, const void* data, int size)
{
    // Normal games and load tests share the ordered sender. The old blocking
    // path is available only as an explicit local benchmark baseline.
    if (LoadTestMode() && LoadTestSynchronousSend()) return SendBlocking(socket, data, size);
    std::shared_ptr<ClientSender> sender;
    {
        std::lock_guard<std::mutex> lock(sendersMutex);
        const auto found = senders.find(socket);
        if (found == senders.end()) return false;
        sender = found->second;
    }
    // true means accepted by the queue, not delivered to the peer.
    return sender->Enqueue(data, size);
}
