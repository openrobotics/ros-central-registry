// Copyright 2026 Open Source Robotics Foundation, Inc.
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// Writes the DEF file of a MinGW DLL from the objects whose symbols it
// exports (see //:windows_def_file.bzl).
//
// Usage: def_gen <llvm-nm> <output.def> <dll name> <objects.rsp>
//
// Exports every external symbol the objects define: functions, and as DATA
// variables, vtables and typeinfo (Itanium ABI read-only data, which
// @llvm//tools:def_file_generator skips: it only knows MSVC's ??_7
// vtables). Like lld's --export-all-symbols, symbols with a '.' or '@' in
// their name (.refptr stubs, constant pools) and DLL entry points are left
// out.
//
// Also leaves out the entities of namespace std. A DLL's objects define (as
// COMDATs) the inline functions, vtables and typeinfo of the std:: types they
// use. Every binary links its own static libc++, so exporting those from the
// DLL makes lld fail with "<symbol> was replaced" when a binary both imports
// one and links libc++'s definition. Functions of the DLL that merely take
// std:: types as arguments are kept.

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <windows.h>
#endif

static int starts_with(const char * s, const char * prefix)
{
  return strncmp(s, prefix, strlen(prefix)) == 0;
}

static const char * skip_call_offset(const char * s)
{
  if (*s == 'n') {
    ++s;
  }
  while (isdigit((unsigned char)*s)) {
    ++s;
  }
  return *s == '_' ? s + 1 : s;
}

static int is_std_symbol(const char * name)
{
  if (!starts_with(name, "_Z")) {
    return 0;
  }
  name += 2;
  if (starts_with(name, "TV") || starts_with(name, "TT") ||
    starts_with(name, "TI") || starts_with(name, "TS") ||
    starts_with(name, "GV"))
  {
    name += 2;
  } else if (starts_with(name, "Th")) {  // Non-virtual thunk.
    name = skip_call_offset(name + 2);
  } else if (starts_with(name, "Tv")) {  // Virtual thunk.
    name = skip_call_offset(skip_call_offset(name + 2));
  }
  if (*name == 'N') {
    ++name;
    while (*name == 'r' || *name == 'V' || *name == 'K') {  // CV-qualifiers.
      ++name;
    }
  }
  return starts_with(name, "St");
}

static int is_excluded(const char * name)
{
  static const char * const kEntryPoints[] = {
    "DllMain", "DllEntryPoint", "DllMainCRTStartup", "__dso_handle",
    "_pei386_runtime_relocator", "do_pseudo_reloc",
  };
  if (strchr(name, '.') != NULL || strchr(name, '@') != NULL ||
    starts_with(name, "__imp_") || is_std_symbol(name))
  {
    return 1;
  }
  for (size_t i = 0; i < sizeof(kEntryPoints) / sizeof(kEntryPoints[0]); ++i) {
    if (strcmp(name, kEntryPoints[i]) == 0) {
      return 1;
    }
  }
  return 0;
}

#ifdef _WIN32
// Runs `command` and returns its standard output. Not _popen(): that runs
// cmd.exe, which Bazel's action environment (no COMSPEC) cannot find.
static HANDLE child_process;

static FILE * run_command(char * command)
{
  SECURITY_ATTRIBUTES attributes = {sizeof(attributes), NULL, TRUE};
  HANDLE read_end;
  HANDLE write_end;
  if (!CreatePipe(&read_end, &write_end, &attributes, 0) ||
    !SetHandleInformation(read_end, HANDLE_FLAG_INHERIT, 0))
  {
    return NULL;
  }
  STARTUPINFOA startup = {0};
  startup.cb = sizeof(startup);
  startup.dwFlags = STARTF_USESTDHANDLES;
  startup.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
  startup.hStdOutput = write_end;
  startup.hStdError = GetStdHandle(STD_ERROR_HANDLE);
  PROCESS_INFORMATION process;
  if (!CreateProcessA(NULL, command, NULL, NULL, TRUE, 0, NULL, NULL, &startup, &process)) {
    fprintf(stderr, "CreateProcess failed: %lu\n", GetLastError());
    CloseHandle(read_end);
    CloseHandle(write_end);
    return NULL;
  }
  CloseHandle(write_end);
  CloseHandle(process.hThread);
  child_process = process.hProcess;
  int fd = _open_osfhandle((intptr_t)read_end, _O_RDONLY);
  return fd == -1 ? NULL : _fdopen(fd, "rb");
}

static int finish_command(FILE * output)
{
  fclose(output);
  DWORD exit_code = 1;
  WaitForSingleObject(child_process, INFINITE);
  GetExitCodeProcess(child_process, &exit_code);
  CloseHandle(child_process);
  return (int)exit_code;
}
#else
static FILE * run_command(char * command) {return popen(command, "r");}
static int finish_command(FILE * output) {return pclose(output);}
#endif

static int compare_strings(const void * a, const void * b)
{
  return strcmp(*(char * const *)a, *(char * const *)b);
}

int main(int argc, char ** argv)
{
  if (argc != 5) {
    fprintf(stderr, "usage: %s <llvm-nm> <output.def> <dll name> <objects.rsp>\n", argv[0]);
    return 2;
  }
  const char * llvm_nm = argv[1];
  const char * output_path = argv[2];
  const char * dll_name = argv[3];
  const char * rsp_path = argv[4];

  size_t command_size = strlen(llvm_nm) + strlen(rsp_path) + 128;
  char * command = malloc(command_size);
  if (command == NULL) {
    return 1;
  }
  snprintf(
    command, command_size,
#ifdef _WIN32
    "\"%s\" --defined-only --extern-only --no-sort -P \"@%s\"",
#else
    "'%s' --defined-only --extern-only --no-sort -P '@%s'",
#endif
    llvm_nm, rsp_path);
  FILE * nm = run_command(command);
  free(command);
  if (nm == NULL) {
    perror(llvm_nm);
    return 1;
  }

  size_t count = 0;
  size_t capacity = 1 << 16;
  char ** symbols = malloc(capacity * sizeof(char *));
  if (symbols == NULL) {
    finish_command(nm);
    return 1;
  }
  char line[16384];
  while (fgets(line, sizeof(line), nm) != NULL) {
    // "<name> <type> <value> <size>"; file headers end with ':'.
    char * type = strchr(line, ' ');
    if (type == NULL) {
      continue;
    }
    *type++ = '\0';
    const int data = *type == 'D' || *type == 'B' || *type == 'R';
    if ((!data && *type != 'T') || type[1] != ' ' || is_excluded(line)) {
      continue;
    }
    if (count == capacity) {
      capacity *= 2;
      char ** grown = realloc(symbols, capacity * sizeof(char *));
      if (grown == NULL) {
        finish_command(nm);
        return 1;
      }
      symbols = grown;
    }
    size_t length = strlen(line);
    char * entry = malloc(length + 2);
    if (entry == NULL) {
      finish_command(nm);
      return 1;
    }
    memcpy(entry, line, length + 1);
    entry[length + 1] = data ? 'D' : 'T';  // Kind, after the terminator.
    symbols[count++] = entry;
  }
  int status = finish_command(nm);
  if (status != 0) {
    fprintf(stderr, "%s failed with status %d\n", llvm_nm, status);
    return 1;
  }

  qsort(symbols, count, sizeof(char *), compare_strings);
  FILE * out = fopen(output_path, "wb");
  if (out == NULL) {
    perror(output_path);
    return 1;
  }
  fprintf(out, "LIBRARY %s\nEXPORTS\n", dll_name);
  for (size_t i = 0; i < count; ++i) {
    if (i > 0 && strcmp(symbols[i], symbols[i - 1]) == 0) {
      continue;  // COMDATs: defined by several objects.
    }
    const char kind = symbols[i][strlen(symbols[i]) + 1];
    fprintf(out, kind == 'D' ? "\t%s DATA\n" : "\t%s\n", symbols[i]);
  }
  return fclose(out) == 0 ? 0 : 1;
}
