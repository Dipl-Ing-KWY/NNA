#include "audio_types.h"
#include "asr_warm_ipc.h"
#include "host_projection_backend.h"
#if defined(ASR_ENABLE_W0_FFN3_MODE) || defined(ASR_ENABLE_W3_FFN3_MODE)
#include "matrix_job_backend.h"
#include "linux_ffn3_matrix_port.h"
#include "fixed_projection_sha256.h"
#endif
#include "inference_worker.h"
#include "sherpa_adapter.h"
#include "wave_queue.h"

#ifdef ASR_LINUX_PROJECTION_EXEC
#include "linux_projection_backend.h"
#endif

#include <array>
#include <chrono>
#include <cmath>
#include <cinttypes>
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <exception>
#include <fstream>
#include <iostream>
#include <iterator>
#include <limits>
#include <memory>
#include <string>
#include <vector>

#include <nlohmann/json.hpp>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#else
#include <cerrno>
#include <sys/wait.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <time.h>
#include <unistd.h>
#endif

namespace {

#if defined(ASR_ENABLE_W0_FFN3_MODE) || defined(ASR_ENABLE_W3_FFN3_MODE)
constexpr char kFfn3ModelSha[] = "206097c02794c8a597ef325aab332589485692e88a397abd5c3eb46a6a264bf4";
constexpr char kPinnedTokensSha[] = "6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd";

bool MatchesFileSha256(const std::string& path, const char* expected) {
  std::ifstream input(path, std::ios::binary);
  if (!input) return false;
  std::vector<std::uint8_t> bytes((std::istreambuf_iterator<char>(input)),
                                  std::istreambuf_iterator<char>());
  if (input.bad()) return false;
  return asr::fixed::Sha256Hex(bytes.data(), bytes.size()) == expected;
}
#endif

const std::size_t kBlockSamples = 4096;
const std::size_t kReadBytes = 16 * 1024;
const std::uint32_t kSampleRate = 16000;
static_assert(sizeof(float) == 4, "f32le input requires 32-bit float");
static_assert(std::numeric_limits<float>::is_iec559,
              "f32le input requires IEEE-754 binary32");

bool IsOk(asr::audio::AudioStatus status) {
  return status == asr::audio::AudioStatus::kOk;
}

#ifdef ASR_LINUX_PROJECTION_EXEC
bool MatchesSha256(const std::string& path, const char* expected) {
  int output[2];
  if (pipe(output) != 0) return false;
  const pid_t child = fork();
  if (child == 0) {
    close(output[0]);
    if (dup2(output[1], STDOUT_FILENO) < 0) _exit(126);
    close(output[1]);
    execl("/usr/bin/sha256sum", "sha256sum", "--", path.c_str(), nullptr);
    _exit(127);
  }
  close(output[1]);
  std::array<char, 65> prefix{};
  size_t bytes = 0;
  while (child > 0 && bytes < prefix.size()) {
    const ssize_t count = read(output[0], prefix.data() + bytes, prefix.size() - bytes);
    if (count < 0 && (errno == EINTR || errno == EAGAIN)) continue;
    if (count <= 0) break;
    bytes += static_cast<size_t>(count);
  }
  close(output[0]);
  if (child < 0) return false;
  pid_t waited;
  int status = 0;
  do { waited = waitpid(child, &status, 0); } while (waited < 0 && errno == EINTR);
  return waited == child && WIFEXITED(status) && WEXITSTATUS(status) == 0 &&
      bytes == prefix.size() && prefix[64] == ' ' &&
      std::memcmp(prefix.data(), expected, 64) == 0;
}
#endif

#ifndef _WIN32
std::uint64_t ClockNs(clockid_t id) {
  timespec now{};
  if (clock_gettime(id, &now) != 0) return 0;
  return static_cast<std::uint64_t>(now.tv_sec) * 1000000000 + now.tv_nsec;
}

class RuntimeProfile {
 public:
  explicit RuntimeProfile(const char* operation)
      : operation_(operation), enabled_(std::getenv("ASR_PROFILE_STREAM") != nullptr) {
    if (!enabled_) return;
    start_ = ClockNs(CLOCK_MONOTONIC);
    cpu_ = ClockNs(CLOCK_THREAD_CPUTIME_ID);
  }

  void End(std::uint64_t samples = 0) const {
    if (!enabled_) return;
    const auto end = ClockNs(CLOCK_MONOTONIC);
    const auto cpu = ClockNs(CLOCK_THREAD_CPUTIME_ID);
    std::fprintf(stderr, "ASR_PROFILE stage=%s start_ns=%" PRIu64 " end_ns=%" PRIu64
                         " cpu_ns=%" PRIu64 " samples=%" PRIu64 "\n",
                 operation_, start_, end, cpu - cpu_, samples);
  }

 private:
  const char* operation_;
  const bool enabled_;
  std::uint64_t start_ = 0;
  std::uint64_t cpu_ = 0;
};

class ProfiledBackend final : public asr::runtime::InferenceBackend {
 public:
  explicit ProfiledBackend(asr::runtime::InferenceBackend& backend) : backend_(backend) {}
  bool Create() override { return Measure("create", [&] { return backend_.Create(); }); }
  bool Feed(const float* samples, std::size_t count, std::uint32_t rate) override {
    return Measure("feed", [&] { return backend_.Feed(samples, count, rate); }, count);
  }
  bool Ready(bool* ready) override { return backend_.Ready(ready); }
  bool Decode() override { return Measure("decode", [&] { return backend_.Decode(); }); }
  bool DecodeRun(const std::shared_ptr<asr::fixed::RunContext>& run) override {
    return Measure("decode", [&] { return backend_.DecodeRun(run); });
  }
  bool Finish() override { return Measure("finish", [&] { return backend_.Finish(); }); }
  bool Text(std::string* text) override { return backend_.Text(text); }
  void Destroy() noexcept override { backend_.Destroy(); }

 private:
  template <typename Function>
  bool Measure(const char* operation, Function call, std::uint64_t samples = 0) {
    const RuntimeProfile profile(operation);
    const bool ok = call();
    profile.End(samples);
    return ok;
  }
  asr::runtime::InferenceBackend& backend_;
};
#endif

class InputReader {
 public:
  explicit InputReader(bool from_stdin, const std::string& path)
      : from_stdin_(from_stdin) {
    if (!from_stdin_) input_.open(path.c_str(), std::ios::binary);
  }

  bool Open() {
    if (!from_stdin_) return static_cast<bool>(input_);
#ifdef _WIN32
    if (_setmode(_fileno(stdin), _O_BINARY) == -1) return false;
#endif
    return true;
  }

  bool Read(unsigned char* data, std::size_t capacity,
            std::size_t* count, bool* eof) {
    if (from_stdin_) {
#ifdef _WIN32
      const int n = _read(_fileno(stdin), data, static_cast<unsigned int>(capacity));
      if (n < 0) return false;
      *count = static_cast<std::size_t>(n);
#else
      ssize_t n;
      do {
        n = ::read(STDIN_FILENO, data, capacity);
      } while (n < 0 && errno == EINTR);
      if (n < 0) return false;
      *count = static_cast<std::size_t>(n);
#endif
      *eof = *count == 0;
      return true;
    }
    input_.read(reinterpret_cast<char*>(data), static_cast<std::streamsize>(capacity));
    const std::streamsize n = input_.gcount();
    if (n < 0 || input_.bad()) return false;
    *count = static_cast<std::size_t>(n);
    *eof = input_.eof();
    return input_ || *eof;
  }

 private:
  bool from_stdin_;
  std::ifstream input_;
};

bool EmitStreamResult(const asr::runtime::InferenceResult& result,
                      const std::chrono::steady_clock::time_point& started) {
  const char* type = nullptr;
  if (result.kind == asr::runtime::InferenceResultKind::kPartial) type = "partial";
  else if (result.kind == asr::runtime::InferenceResultKind::kFinal) type = "final";
  else if (result.kind == asr::runtime::InferenceResultKind::kInterrupted) type = "interrupted";
  else return true;
  const auto elapsed = std::chrono::duration_cast<std::chrono::microseconds>(
      std::chrono::steady_clock::now() - started).count();
  nlohmann::ordered_json line;
  line["type"] = type;
  line["epoch"] = result.epoch;
  line["generation"] = result.generation;
  line["chunk"] = result.chunk;
  line["samples"] = result.samples;
  if (result.samples == 0) line["last_sample_index"] = nullptr;
  else line["last_sample_index"] = result.samples - 1;
  line["monotonic_us"] = elapsed;
  line["text"] = result.text;
  std::cout << line.dump(-1, ' ', false, nlohmann::json::error_handler_t::replace) << '\n';
  std::cout.flush();
  return static_cast<bool>(std::cout);
}

bool DrainResults(asr::runtime::InferenceWorker* worker, bool stream_output,
                  const std::chrono::steady_clock::time_point& started,
                  std::string* final_text, std::uint64_t* decode_calls,
                  bool* have_final, bool* interrupted) {
  asr::runtime::InferenceResult result;
  for (;;) {
    const auto status = worker->TryPopResult(&result);
    if (status == asr::audio::AudioStatus::kEmpty) return true;
    if (!IsOk(status)) return false;
    if (result.kind == asr::runtime::InferenceResultKind::kFinal) {
      if (have_final != nullptr) *have_final = true;
      if (final_text != nullptr) *final_text = result.text;
      if (decode_calls != nullptr) *decode_calls = result.chunk;
    } else if (result.kind == asr::runtime::InferenceResultKind::kInterrupted) {
      if (interrupted != nullptr) *interrupted = true;
    }
    if (stream_output) {
      if (!EmitStreamResult(result, started)) return false;
    } else if (result.kind == asr::runtime::InferenceResultKind::kInterrupted) {
      return false;
    }
  }
}

#ifndef _WIN32
bool WaitFd(int fd, short events, int timeout_ms) {
  pollfd item{fd, events, 0};
  int result;
  do { result = poll(&item, 1, timeout_ms); } while (result < 0 && errno == EINTR);
  return result > 0 && (item.revents & (events | POLLHUP | POLLERR | POLLNVAL));
}

bool WriteTimed(int fd, const void* data, std::size_t size) {
  const auto* cursor = static_cast<const unsigned char*>(data);
  while (size) {
    if (!WaitFd(fd, POLLOUT, asr::warm_ipc::kNoProgressTimeoutMs)) return false;
    const ssize_t count = ::write(fd, cursor, size);
    if (count < 0 && errno == EINTR) continue;
    if (count <= 0) return false;
    cursor += count;
    size -= static_cast<std::size_t>(count);
  }
  return true;
}

bool SendByte(int fd, char value) {
  ssize_t count;
  do { count = send(fd, &value, 1, MSG_NOSIGNAL); } while (count < 0 && errno == EINTR);
  return count == 1;
}

bool ReceiveByte(int fd, char* value) {
  if (!value || !WaitFd(fd, POLLIN, asr::warm_ipc::kNoProgressTimeoutMs)) return false;
  char packet[2]{};
  iovec vector{packet, sizeof(packet)};
  msghdr message{};
  message.msg_iov = &vector;
  message.msg_iovlen = 1;
  ssize_t count;
  do { count = recvmsg(fd, &message, 0); } while (count < 0 && errno == EINTR);
  if (count != 1 || (message.msg_flags & MSG_TRUNC)) return false;
  *value = packet[0];
  return true;
}

bool ReceiveDecision(int fd, char* value) {
  if (!ReceiveByte(fd, value)) return false;
  pollfd pending{fd, POLLIN, 0};
  int status;
  do { status = poll(&pending, 1, 0); } while (status < 0 && errno == EINTR);
  return status == 0;
}

bool NoQueuedControlPacket(int fd) {
  pollfd pending{fd, POLLIN, 0};
  int status;
  do { status = poll(&pending, 1, 0); } while (status < 0 && errno == EINTR);
  return status == 0;
}

struct WarmDescriptors {
  int fds[3] = {-1, -1, -1};
  std::size_t count = 0;
  void Close() {
    for (std::size_t i = 0; i < count && i < 3; ++i)
      if (fds[i] >= 0) close(fds[i]);
    count = 0;
  }
};

bool ReceiveWarmHello(int socket_fd, WarmDescriptors* descriptors) {
  char payload[128]{};
  iovec vector{payload, sizeof(payload)};
  alignas(cmsghdr) char control[CMSG_SPACE(sizeof(int) * 16)]{};
  msghdr message{};
  message.msg_iov = &vector;
  message.msg_iovlen = 1;
  message.msg_control = control;
  message.msg_controllen = sizeof(control);
  ssize_t count;
  do { count = recvmsg(socket_fd, &message, MSG_CMSG_CLOEXEC); }
  while (count < 0 && errno == EINTR);
  if (count < 0) return false;
  bool valid = count == static_cast<ssize_t>(sizeof(asr::warm_ipc::kSessionHello) - 1) &&
      std::memcmp(payload, asr::warm_ipc::kSessionHello, count) == 0 &&
      !(message.msg_flags & (MSG_TRUNC | MSG_CTRUNC));
  for (cmsghdr* header = CMSG_FIRSTHDR(&message); header;
       header = CMSG_NXTHDR(&message, header)) {
    if (header->cmsg_level != SOL_SOCKET || header->cmsg_type != SCM_RIGHTS ||
        header->cmsg_len < CMSG_LEN(0)) {
      valid = false;
      continue;
    }
    const std::size_t bytes = header->cmsg_len - CMSG_LEN(0);
    if (bytes % sizeof(int)) valid = false;
    const std::size_t number = bytes / sizeof(int);
    const int* received = reinterpret_cast<const int*>(CMSG_DATA(header));
    for (std::size_t i = 0; i < number; ++i) {
      if (descriptors->count < 3) descriptors->fds[descriptors->count++] = received[i];
      else { close(received[i]); valid = false; }
    }
  }
  if (descriptors->count != 3) valid = false;
  if (valid) {
    const int expected[] = {O_RDONLY, O_WRONLY, O_WRONLY};
    for (int i = 0; i < 3; ++i) {
      struct stat info{};
      const int flags = fcntl(descriptors->fds[i], F_GETFL);
      if (flags < 0 || (flags & O_ACCMODE) != expected[i] ||
          fstat(descriptors->fds[i], &info) != 0 || !S_ISFIFO(info.st_mode) ||
          (i > 0 && fcntl(descriptors->fds[i], F_SETFL, flags | O_NONBLOCK) != 0)) {
        valid = false;
        break;
      }
    }
  }
  if (!valid) descriptors->Close();
  return valid;
}

bool EmitWarmResult(int fd, const asr::runtime::InferenceResult& result,
                    std::uint64_t started_ns) {
  const char* type = result.kind == asr::runtime::InferenceResultKind::kPartial ? "partial" :
      result.kind == asr::runtime::InferenceResultKind::kFinal ? "final" :
      result.kind == asr::runtime::InferenceResultKind::kInterrupted ? "interrupted" : nullptr;
  if (!type) return true;
  const std::uint64_t now = ClockNs(CLOCK_MONOTONIC);
  nlohmann::ordered_json line;
  line["type"] = type;
  line["epoch"] = result.epoch;
  line["generation"] = result.generation;
  line["chunk"] = result.chunk;
  line["samples"] = result.samples;
  if (result.samples == 0) line["last_sample_index"] = nullptr;
  else line["last_sample_index"] = result.samples - 1;
  line["monotonic_us"] = (now - started_ns) / 1000;
  line["text"] = result.text;
  const std::string encoded = line.dump(-1, ' ', false, nlohmann::json::error_handler_t::replace) + "\n";
  return WriteTimed(fd, encoded.data(), encoded.size());
}

bool DrainWarmResults(asr::runtime::InferenceWorker* worker, int output_fd,
                      std::uint64_t started_ns, bool* have_final) {
  asr::runtime::InferenceResult result;
  for (;;) {
    const auto status = worker->TryPopResult(&result);
    if (status == asr::audio::AudioStatus::kEmpty) return true;
    if (!IsOk(status)) return false;
    if (result.kind == asr::runtime::InferenceResultKind::kFinal) *have_final = true;
    if (!EmitWarmResult(output_fd, result, started_ns)) return false;
  }
}

bool WarmSession(int control_fd, WarmDescriptors* descriptors,
                 asr::runtime::InferenceBackend& backend,
                 std::uint64_t sequence) {
  const std::uint64_t start = ClockNs(CLOCK_MONOTONIC);
  std::fprintf(stderr, "ASR_WARM_SESSION start_ns=%" PRIu64 " stream_seq=%" PRIu64 "\n", start, sequence);
  bool ok = false;
  bool started = false;
  bool have_final = false;
  bool feed_logged = false;
  std::uint64_t total_samples = 0;
  const std::uint64_t session_epoch = 1;
  const std::uint64_t session_generation = 1;
  {
    asr::audio::WaveQueue queue(4, kBlockSamples, 4 * kBlockSamples);
    asr::runtime::InferenceWorker worker(queue, backend, 4);
    if (IsOk(worker.Start(session_epoch, session_generation, kSampleRate))) {
      started = true;
      const std::uint64_t ready_ns = ClockNs(CLOCK_MONOTONIC);
      std::fprintf(stderr, "ASR_WARM_STREAM_READY t_ns=%" PRIu64 " stream_seq=%" PRIu64 "\n",
                   ready_ns, sequence);
      if (!WriteTimed(descriptors->fds[2], &asr::warm_ipc::kReady, 1)) goto done;
      close(descriptors->fds[2]); descriptors->fds[2] = -1;
      std::array<unsigned char, kReadBytes + 3> bytes{};
      std::size_t residual = 0;
      bool eof = false;
      bool finish_received = false;
      while (!eof) {
        pollfd active[2] = {{descriptors->fds[0], POLLIN, 0}, {control_fd, POLLIN, 0}};
        int polled;
        do { polled = poll(active, 2, asr::warm_ipc::kNoProgressTimeoutMs); }
        while (polled < 0 && errno == EINTR);
        if (polled <= 0) goto done;
        if (active[1].revents & (POLLIN | POLLHUP | POLLERR | POLLNVAL)) {
          char decision = 0;
          if (!ReceiveDecision(control_fd, &decision)) goto done;
          if (decision == asr::warm_ipc::kAbort) goto done;
          if (decision != asr::warm_ipc::kFinish || finish_received) goto done;
          finish_received = true;
        }
        if (active[0].revents & (POLLERR | POLLNVAL)) goto done;
        if (!(active[0].revents & (POLLIN | POLLHUP))) continue;
        ssize_t got;
        do { got = read(descriptors->fds[0], bytes.data() + residual, kReadBytes); }
        while (got < 0 && errno == EINTR);
        if (got < 0) goto done;
        eof = got == 0;
        const std::size_t available = residual + static_cast<std::size_t>(got);
        const std::size_t complete = available - available % 4;
        const std::size_t samples_count = complete / 4;
        if (samples_count > (std::numeric_limits<std::uint64_t>::max)() - total_samples) goto done;
        if (samples_count) {
          if (!feed_logged) {
            std::fprintf(stderr, "ASR_WARM_FEED stream=%" PRIu64 " t_ns=%" PRIu64
                                 " samples=%zu\n", sequence,
                         ClockNs(CLOCK_MONOTONIC), samples_count);
            feed_logged = true;
          }
          std::vector<float> samples(samples_count);
          for (std::size_t i = 0; i < samples_count; ++i) {
            const std::uint32_t bits = static_cast<std::uint32_t>(bytes[4 * i]) |
                (static_cast<std::uint32_t>(bytes[4 * i + 1]) << 8) |
                (static_cast<std::uint32_t>(bytes[4 * i + 2]) << 16) |
                (static_cast<std::uint32_t>(bytes[4 * i + 3]) << 24);
            std::memcpy(&samples[i], &bits, sizeof(float));
            if (!std::isfinite(samples[i])) goto done;
          }
          asr::audio::WaveBlock block;
          block.epoch = session_epoch;
          block.first_model_sample_index = total_samples;
          block.sample_rate_hz = kSampleRate;
          block.samples = samples;
          if (!IsOk(queue.TryPushData(block))) goto done;
          const auto step = worker.Step();
          total_samples += samples_count;
          if (!DrainWarmResults(&worker, descriptors->fds[1], start, &have_final) || !IsOk(step)) goto done;
        }
        residual = available - complete;
        for (std::size_t i = 0; i < residual; ++i) bytes[i] = bytes[complete + i];
        if (eof && residual) goto done;
      }
      if (!finish_received) {
        char decision = 0;
        if (!ReceiveDecision(control_fd, &decision) || decision != asr::warm_ipc::kFinish) goto done;
      } else if (!NoQueuedControlPacket(control_fd)) goto done;
      asr::audio::EndOfInput end;
      end.epoch = session_epoch;
      end.total_source_samples = total_samples;
      end.total_output_samples = total_samples;
      if (!IsOk(queue.PublishEof(end))) goto done;
      const auto step = worker.Step();
      if (!DrainWarmResults(&worker, descriptors->fds[1], start, &have_final) ||
          !IsOk(step) || !have_final) goto done;
      ok = true;
    }
  }
done:
  if (!started) backend.Destroy();
  for (int i = 0; i < 3; ++i) {
    if (descriptors->fds[i] >= 0) close(descriptors->fds[i]);
    descriptors->fds[i] = -1;
  }
  const std::uint64_t end = ClockNs(CLOCK_MONOTONIC);
  std::fprintf(stderr, "ASR_WARM_SESSION end_ns=%" PRIu64 " stream_seq=%" PRIu64 " status=%s\n",
               end, sequence, ok ? "success" : "failure");
  SendByte(control_fd, ok ? asr::warm_ipc::kSuccess : asr::warm_ipc::kFailure);
  return ok;
}

int RunWarmServer(const char* model, const char* tokens, const char* path) {
  if (!model || !tokens || !path || !*path) return 2;
  sockaddr_un address{};
  socklen_t address_length = 0;
  if (!asr::warm_ipc::Connect(path, &address, &address_length)) return 2;
  struct stat existing{};
  if (lstat(path, &existing) == 0 || errno != ENOENT) {
    std::fprintf(stderr, "warm socket path already exists or cannot be checked\n");
    return 1;
  }
  std::unique_ptr<asr::runtime::InferenceBackend> backend =
      asr::runtime::make_sherpa_backend(model, tokens, nullptr);
  const std::uint64_t preload_start = ClockNs(CLOCK_MONOTONIC);
  const bool prepared = asr::runtime::prepare_sherpa_backend(backend.get());
  const std::uint64_t preload_end = ClockNs(CLOCK_MONOTONIC);
  std::fprintf(stderr, "ASR_WARM_MODEL_LOADED start_ns=%" PRIu64 " end_ns=%" PRIu64
                       " status=%s\n", preload_start, preload_end,
               prepared ? "success" : "failure");
  if (!prepared) {
    std::fprintf(stderr, "warm recognizer preload failed\n");
    return 1;
  }
  ProfiledBackend profiled(*backend);
  const int listener = socket(AF_UNIX, SOCK_SEQPACKET | SOCK_CLOEXEC, 0);
  if (listener < 0) return 1;
  bool bound = false;
  int result = 1;
  mode_t old_mask = umask(0077);
  if (bind(listener, reinterpret_cast<sockaddr*>(&address), address_length) == 0) {
    bound = true;
    if (chmod(path, 0600) == 0 && listen(listener, 4) == 0) {
      std::fprintf(stderr, "ASR_WARM_READY t_ns=%" PRIu64 " socket=%s\n",
                   ClockNs(CLOCK_MONOTONIC), path);
      std::fflush(stderr);
      signal(SIGPIPE, SIG_IGN);
      std::uint64_t sequence = 0;
      result = 0;
      for (;;) {
        int client;
        do { client = accept4(listener, nullptr, nullptr, SOCK_CLOEXEC); }
        while (client < 0 && errno == EINTR);
        if (client < 0) { result = 1; break; }
        WarmDescriptors descriptors;
        const bool received = WaitFd(client, POLLIN, asr::warm_ipc::kHandshakeTimeoutMs) &&
                              ReceiveWarmHello(client, &descriptors);
        if (received && sequence != (std::numeric_limits<std::uint64_t>::max)()) {
          ++sequence;
          WarmSession(client, &descriptors, profiled, sequence);
        } else {
          descriptors.Close();
          SendByte(client, asr::warm_ipc::kFailure);
        }
        close(client);
      }
    }
  }
  umask(old_mask);
  close(listener);
  if (bound) unlink(path);
  return result;
}

#endif

bool Run(const std::string& mode, const std::string& model,
         const std::string& tokens, const std::string& input_path,
         bool from_stdin, std::string* transcript,
         std::uint64_t* decode_calls) {
  const bool stream_output = from_stdin;
  const auto started = std::chrono::steady_clock::now();
#ifndef _WIN32
  if (const char* warm_socket = std::getenv("ASR_WARM_SOCKET")) {
    if (*warm_socket && mode != "CPU_ONLY") {
      std::cerr << "ASR_WARM_SOCKET is valid only in CPU_ONLY mode\n";
      return false;
    }
  }
#endif
  InputReader input(from_stdin, input_path);
  if (!input.Open()) {
    std::cerr << (from_stdin ? "stdin: cannot set binary mode\n" : "wave input open failed\n");
    return false;
  }

  std::shared_ptr<asr::fixed::Backend> projection_backend;
  if (mode == "OFFLINE_FIXED")
    projection_backend = asr::hal::make_host_projection_backend();
#ifdef ASR_ENABLE_W0_FFN3_MODE
  std::shared_ptr<asr::hal::MatrixJobBackend> w0_backend;
  if (mode == "W0_FFN3") {
    if (!MatchesFileSha256(model, kFfn3ModelSha) ||
        !MatchesFileSha256(tokens, kPinnedTokensSha)) {
      std::cerr << "W0_FFN3 model or tokens identity mismatch\n";
      return false;
    }
    try {
      w0_backend = std::make_shared<asr::hal::MatrixJobBackend>(
          asr::hal::make_linux_ffn3_fd_port(true));
    } catch (const std::exception& error) {
      std::cerr << "W0_FFN3 transport unavailable: " << error.what() << '\n';
      return false;
    }
    projection_backend = w0_backend;
  }
#endif
#ifdef ASR_ENABLE_W3_FFN3_MODE
  std::shared_ptr<asr::hal::MatrixJobBackend> w3_backend;
  if (mode == "W3_FFN3") {
    if (!MatchesFileSha256(model, kFfn3ModelSha) ||
        !MatchesFileSha256(tokens, kPinnedTokensSha)) {
      std::cerr << "W3_FFN3 model or tokens identity mismatch\n";
      return false;
    }
    try {
      w3_backend = std::make_shared<asr::hal::MatrixJobBackend>(
          asr::hal::make_linux_w3_ffn3_fd_port(true));
    } catch (const std::exception& error) {
      std::cerr << "W3_FFN3 transport unavailable: " << error.what() << '\n';
      return false;
    }
    projection_backend = w3_backend;
  }
#endif
#ifdef ASR_LINUX_PROJECTION_EXEC
  if (mode == "HYBRID") {
    const bool dual_model = MatchesSha256(model, "82328cc4f12a4c19752b44ea1c466558b0bc209ba8d1aa7c078078ad4d71eca6");
#ifdef ASR_POINTWISE_CONV1
#include "pointwise_conv1_models.inc"
    const bool accepted_model = dual_model || MatchesSha256(model, kConvCpuModelSha) ||
        MatchesSha256(model, kConvPlModelSha);
#else
    const bool accepted_model = dual_model;
#endif
    if (!accepted_model ||
        !MatchesSha256(tokens, "6fed8c6c248516f38e7faa19404b57413e8ce259f1cbc1fa4aebc86eac32fdfd")) {
      std::cerr << "HYBRID model or tokens identity mismatch\n";
      return false;
    }
    projection_backend = asr::hal::make_linux_projection_backend();
    if (!projection_backend) return false;
  }
#endif
  std::unique_ptr<asr::runtime::InferenceBackend> backend =
      asr::runtime::make_sherpa_backend(model, tokens, projection_backend);
  asr::audio::WaveQueue queue(4, kBlockSamples, 4 * kBlockSamples);
#ifndef _WIN32
  ProfiledBackend profiled(*backend);
  auto& worker_backend = std::getenv("ASR_PROFILE_STREAM") ?
      static_cast<asr::runtime::InferenceBackend&>(profiled) : *backend;
  asr::runtime::InferenceWorker worker(queue, worker_backend, 4);
#else
  asr::runtime::InferenceWorker worker(queue, *backend, 4);
#endif
  if (!IsOk(worker.Start(1, 1, kSampleRate))) {
    std::cerr << (from_stdin ? "stdin: inference worker start failed\n" : "");
    return false;
  }
#ifndef _WIN32
  if (stream_output && (mode == "CPU_ONLY" || mode == "HYBRID") && std::getenv("ASR_MIC_READY_FD3")) {
    if (write(3, "R", 1) != 1) return false;
    close(3);
  }
#endif

  std::array<unsigned char, kReadBytes + 3> bytes{};
  std::size_t residual = 0;
  std::uint64_t total_samples = 0;
  bool have_final = false;
  bool interrupted = false;
  bool eof = false;
  while (!eof) {
    std::size_t got = 0;
#ifndef _WIN32
    const RuntimeProfile read_profile("read_stdin");
#endif
    if (!input.Read(bytes.data() + residual, kReadBytes, &got, &eof)) {
      std::cerr << (from_stdin ? "stdin: read error\n" : "wave input read failed\n");
      return false;
    }
    const std::size_t available = residual + got;
    const std::size_t complete_bytes = available - available % 4;
    const std::size_t sample_count = complete_bytes / 4;
#ifndef _WIN32
    read_profile.End(sample_count);
#endif
    if (sample_count > (std::numeric_limits<std::uint64_t>::max)() - total_samples) {
      std::cerr << (from_stdin ? "stdin: sample count overflow\n" : "wave input sample count overflow\n");
      return false;
    }
    if (sample_count != 0) {
      std::vector<float> samples(sample_count);
      for (std::size_t i = 0; i < sample_count; ++i) {
        const std::uint32_t bits = static_cast<std::uint32_t>(bytes[4 * i]) |
            (static_cast<std::uint32_t>(bytes[4 * i + 1]) << 8) |
            (static_cast<std::uint32_t>(bytes[4 * i + 2]) << 16) |
            (static_cast<std::uint32_t>(bytes[4 * i + 3]) << 24);
        std::memcpy(&samples[i], &bits, sizeof(float));
        if (!std::isfinite(samples[i])) {
          std::cerr << (from_stdin ? "stdin: non-finite sample at index " : "wave input non-finite sample at index ")
                    << (total_samples + i) << '\n';
          return false;
        }
      }
      asr::audio::WaveBlock block;
      block.epoch = 1;
      block.first_model_sample_index = total_samples;
      block.sample_rate_hz = kSampleRate;
      block.samples = samples;
      if (!IsOk(queue.TryPushData(block))) {
        std::cerr << "inference worker DATA publish failed\n";
        return false;
      }
      const auto step_status = worker.Step();
      total_samples += static_cast<std::uint64_t>(sample_count);
      if (!DrainResults(&worker, stream_output, started, transcript, decode_calls,
                        &have_final, &interrupted)) {
        std::cerr << (stream_output ? "stdout: write error\n" : "inference result read failed\n");
        return false;
      }
      if (!IsOk(step_status)) {
        std::cerr << "inference worker DATA step failed\n";
        return false;
      }
      if (interrupted) {
        std::cerr << "inference worker interrupted\n";
        return false;
      }
    }
    residual = available - complete_bytes;
    for (std::size_t i = 0; i < residual; ++i) bytes[i] = bytes[complete_bytes + i];
    if (eof && residual != 0) {
      std::cerr << (from_stdin ? "stdin: trailing bytes do not form a complete sample\n"
                               : "wave input byte count is not a multiple of four\n");
      return false;
    }
  }

  asr::audio::EndOfInput end;
  end.epoch = 1;
  end.total_source_samples = total_samples;
  end.total_output_samples = total_samples;
  if (!IsOk(queue.PublishEof(end))) {
    std::cerr << "inference worker EOF publish failed\n";
    return false;
  }
  const auto eof_status = worker.Step();
  if (!DrainResults(&worker, stream_output, started, transcript, decode_calls,
                    &have_final, &interrupted)) {
    std::cerr << (stream_output ? "stdout: write error\n" : "inference result read failed\n");
    return false;
  }
  if (!IsOk(eof_status)) {
    std::cerr << (stream_output ? "stdin: inference worker EOF failed\n"
                                : "inference worker EOF failed\n");
    return false;
  }
  if (interrupted || !have_final) {
    std::cerr << (interrupted ? "inference worker interrupted\n"
                              : "inference worker did not publish final\n");
    return false;
  }
#ifdef ASR_ENABLE_W0_FFN3_MODE
  if (mode == "W0_FFN3") {
    const auto counts = w0_backend->counters();
    if (counts.b_loads != 1 || counts.submits == 0 || counts.submits != *decode_calls ||
        counts.irq_retired != counts.submits ||
        counts.c_bytes != counts.submits * 32u * 192u * sizeof(std::int32_t)) {
      std::cerr << "W0_FFN3 graph did not produce only fully retired FFN3 jobs\n";
      return false;
    }
    std::cerr << "ASR_W0_FFN3 b_loads=" << counts.b_loads
              << " jobs=" << counts.submits << " irq_retired=" << counts.irq_retired
              << " c_bytes=" << counts.c_bytes << '\n';
  }
#endif
#ifdef ASR_ENABLE_W3_FFN3_MODE
  if (mode == "W3_FFN3") {
    const auto counts = w3_backend->counters();
    const std::uint64_t expected_c_bytes =
        counts.submits * 32u * 192u * sizeof(std::int32_t);
    if (counts.b_loads != 1 || !counts.submits || counts.submits != *decode_calls ||
        counts.irq_retired != counts.submits || counts.c_bytes != expected_c_bytes) {
      std::cerr << "W3_FFN3 graph did not produce fully retired FFN3 jobs\n";
      return false;
    }
    std::cerr << "ASR_W3_FFN3 b_loads=" << counts.b_loads
              << " jobs=" << counts.submits << " irq_retired=" << counts.irq_retired
              << " c_bytes=" << counts.c_bytes << '\n';
  }
#endif
  return true;
}

}  // namespace

int main(int argc, char** argv) {
#ifndef _WIN32
  if (argc == 5 && std::strcmp(argv[1], "--warm-server") == 0)
    return RunWarmServer(argv[2], argv[3], argv[4]);
#endif
  if (argc != 5) {
    std::cerr << "usage: asr-sherpa-file MODE MODEL TOKENS WAVE.f32le|-\n";
    return 2;
  }
  const std::string mode(argv[1]);
  if (mode != "CPU_ONLY" && mode != "OFFLINE_FIXED"
#ifdef ASR_LINUX_PROJECTION_EXEC
      && mode != "HYBRID"
#endif
#ifdef ASR_ENABLE_W0_FFN3_MODE
      && mode != "W0_FFN3"
#endif
#ifdef ASR_ENABLE_W3_FFN3_MODE
      && mode != "W3_FFN3"
#endif
  ) {
    std::cerr << "unsupported mode\n";
    return 2;
  }
  const bool from_stdin = std::string(argv[4]) == "-";
#ifdef ASR_ENABLE_W0_FFN3_MODE
  if (mode == "W0_FFN3" && from_stdin) {
    std::cerr << "W0_FFN3 requires file input so retirement is checked before success output\n";
    return 2;
  }
#endif
#ifdef ASR_ENABLE_W3_FFN3_MODE
  if (mode == "W3_FFN3" && from_stdin) {
    std::cerr << "W3_FFN3 requires file input so retirement is checked before success output\n";
    return 2;
  }
#endif
  std::string transcript;
  std::uint64_t decode_calls = 0;
  try {
    if (!Run(mode, argv[2], argv[3], argv[4], from_stdin,
             &transcript, &decode_calls)) {
      if (!from_stdin) std::cerr << "sherpa file inference failed\n";
      return 1;
    }
  } catch (const std::exception& error) {
    std::cerr << (from_stdin ? "stdin inference failed: " : "sherpa file inference failed: ")
              << error.what() << '\n';
    return 1;
  } catch (...) {
    std::cerr << (from_stdin ? "stdin inference failed\n" : "sherpa file inference failed\n");
    return 1;
  }
  if (from_stdin) return 0;
  std::cout << "transcript=" << transcript << "\n";
  std::cout << "decode_calls=" << decode_calls << "\n";
  std::cout << "PASS sherpa file\n";
  return 0;
}
