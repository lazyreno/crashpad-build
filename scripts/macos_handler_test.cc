// Standalone consumer of the staged SDK. Each scenario runs in a fresh process.
#include <libproc.h>
#include <mach/mach.h>
#include <servers/bootstrap.h>
#include <signal.h>
#include <unistd.h>

#include <cstdio>
#include <cstdlib>
#include <fstream>
#include <string>
#include <vector>

#include "client/crash_report_database.h"
#include "client/crashpad_client.h"
#include "client/simulate_crash.h"
#include "snapshot/cpu_context.h"
#include "snapshot/minidump/process_snapshot_minidump.h"
#include "util/file/file_reader.h"
#include "util/mach/bootstrap.h"
#include "util/mach/child_port_handshake.h"
#include "util/mach/exception_ports.h"
#include "util/mach/exception_types.h"

#ifdef DENY_EXCEPTION_PORTS
// Linked only into the failure probe. A failed handshake alone must not pass.
static bool registration_attempted = false;
extern "C" kern_return_t task_set_exception_ports(task_t,
                                                  exception_mask_t mask,
                                                  mach_port_t port,
                                                  exception_behavior_t,
                                                  thread_state_flavor_t) {
  registration_attempted = (mask & EXC_MASK_CRASH) && MACH_PORT_VALID(port);
  return KERN_FAILURE;
}
#endif

namespace {

constexpr char kGroup[] = "test.crashpad.restart";

bool CheckInFailure() {
  crashpad::ChildPortHandshake handshake;
  auto reader =
      handshake.ClientReadFD();  // Keep the pipe open through check-in.
  bootstrap_port = MACH_PORT_NULL;
  using Right = crashpad::ChildPortHandshake::PortRightType;
  return handshake.RunServer(
#ifdef SANDBOX_HANDLER
             kGroup,
#endif
             Right::kReceiveRight) == MACH_PORT_NULL;
}

#ifndef DENY_EXCEPTION_PORTS
bool VerifyCrash(const base::FilePath& db,
                 const std::string& executable,
                 const std::string& pid) {
  using Database = crashpad::CrashReportDatabase;
  auto database = Database::InitializeWithoutCreating(db);
  std::vector<Database::Report> reports;
  if (!database ||
      database->GetPendingReports(&reports) != Database::kNoError ||
      reports.size() != 1) {
    fprintf(stderr, "Expected one pending crash report\n");
    return false;
  }

  crashpad::FileReader file;
  crashpad::ProcessSnapshotMinidump snapshot;
  if (!file.Open(reports.front().file_path) || !snapshot.Initialize(&file) ||
      std::to_string(snapshot.ProcessID()) != pid) {
    fprintf(stderr, "Expected a readable minidump for pid %s\n", pid.c_str());
    return false;
  }
  const auto modules = snapshot.Modules();
  if (modules.empty() || modules.front()->Name() != executable) {
    fprintf(stderr, "Unexpected main module in minidump\n");
    return false;
  }
  const auto* exception = snapshot.Exception();
  if (!exception || exception->Codes().size() < 2 ||
      exception->Codes()[0] != EXC_CRASH) {
    fprintf(stderr, "Missing EXC_CRASH in minidump\n");
    return false;
  }
  int signal = 0;
  crashpad::ExcCrashRecoverOriginalException(exception->Codes()[1], nullptr,
                                             &signal);
  if (signal != SIGABRT || !exception->Context() ||
      !exception->Context()->InstructionPointer()) {
    fprintf(stderr, "Missing SIGABRT exception context\n");
    return false;
  }
  for (const auto* thread : snapshot.Threads()) {
    if (thread->ThreadID() == exception->ThreadID()) {
      printf("SIGABRT dump verified: pid %s, thread %llu, module %s\n",
             pid.c_str(), thread->ThreadID(), executable.c_str());
      return true;
    }
  }
  fprintf(stderr, "Missing exception thread\n");
  return false;
}

pid_t HandlerPid(const std::string& path) {
  pid_t pids[2];
  char exe[PROC_PIDPATHINFO_MAXSIZE];
  if (proc_listpidspath(PROC_ALL_PIDS, 0, path.c_str(), 0, pids,
                        sizeof(pids)) != sizeof(pid_t) ||
      pids[0] <= 1 || proc_pidpath(pids[0], exe, sizeof(exe)) <= 0 ||
      path != exe) {
    return -1;
  }
  return pids[0];
}

bool Restart(const std::string& handler,
             const base::FilePath& db,
             mach_port_t expected_port) {
  using Database = crashpad::CrashReportDatabase;
  using Ports = crashpad::ExceptionPorts;
  Ports task(Ports::kTargetTypeTask, MACH_PORT_NULL);
  auto database = Database::InitializeWithoutCreating(db);
  if (!database)
    return false;
  pid_t previous = -1;
  for (size_t count = 1; count <= 3; ++count) {
    pid_t pid = -1;
    for (int i = 0; i < 100; ++i) {
      pid = HandlerPid(handler);
      if (pid > 1 && pid != previous)
        break;
      usleep(50000);
    }
    if (pid <= 1 || pid == previous)
      return false;
    Ports::ExceptionHandlerVector handlers;
    if (!task.GetExceptionPorts(EXC_MASK_CRASH, &handlers) ||
        handlers.size() != 1 || handlers[0].port != expected_port) {
      return false;
    }
    CRASHPAD_SIMULATE_CRASH();
    std::vector<Database::Report> reports;
    if (database->GetPendingReports(&reports) != Database::kNoError ||
        reports.size() != count) {
      return false;
    }
    for (const auto& report : reports) {
      std::ifstream dump(report.file_path.value(), std::ios::binary);
      char magic[4];
      if (!dump.read(magic, sizeof(magic)) ||
          std::string(magic, sizeof(magic)) != "MDMP")
        return false;
    }
    if (HandlerPid(handler) != pid)
      return false;
    printf("handler %d captured report %zu\n", pid, count);
    if (count < 3 && kill(pid, SIGKILL) != 0)
      return false;
    previous = pid;
  }
  return true;
}
#endif

}  // namespace

int main(int argc, char** argv) {
#ifndef DENY_EXCEPTION_PORTS
  if (argc == 4 && std::string(argv[1]) == "verify") {
    const auto db = base::FilePath(argv[2]).Append("db");
    return VerifyCrash(db, argv[0], argv[3]) ? 0 : 1;
  }
#endif
  if (argc != 3)
    return 2;
  const std::string mode = argv[1];
  if (mode == "check-in")
    return CheckInFailure() ? 0 : 1;
  const base::FilePath root(argv[2]);
  const auto handler = root.Append("handler-under-test");
  const auto db = root.Append("db");
  std::vector<std::string> flags{"--no-periodic-tasks"};
#ifdef SANDBOX_HANDLER
  flags.push_back(std::string("--handshake-app-group=") + kGroup);
#endif
  crashpad::CrashpadClient client;
#ifdef DENY_EXCEPTION_PORTS
  if (mode == "service") {
    const auto name = std::string(kGroup) + "." + std::to_string(getpid());
    auto receive = crashpad::BootstrapCheckIn(name);
    if (!receive.is_valid())
      return 1;
    const bool connected = client.SetHandlerMachService(name);
    return registration_attempted && !connected ? 0 : 1;
  }
  if (mode != "start")
    return 2;
  const bool started =
      client.StartHandler(handler, db, db, "", {}, flags, false, false);
  return registration_attempted && !started ? 0 : 1;
#else
  if (mode != "restart" && mode != "crash")
    return 2;
  if (!client.StartHandler(handler, db, db, "", {}, flags, true, false))
    return 1;
  if (mode == "crash")
    std::abort();
  const auto port = client.GetHandlerMachPort();
  return Restart(handler.value(), db, port.get()) ? 0 : 1;
#endif
}
