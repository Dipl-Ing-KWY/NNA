# Included only by the opt-in staged sherpa build.
set(ASR_ROOT "${CMAKE_CURRENT_LIST_DIR}/../..")
set(ASR_RUNTIME "${ASR_ROOT}/ps/app/runtime")
set(ASR_HAL "${ASR_ROOT}/ps/pl_hal")
set(ASR_OP "${ASR_ROOT}/ps/ort_custom_op")

target_compile_definitions(sherpa-onnx-core PUBLIC ASR_FIXED_ORT_DECODE)
target_include_directories(sherpa-onnx-core PUBLIC "${ASR_ROOT}/ps/include")
target_include_directories(sherpa-onnx-core PRIVATE
  "${ASR_OP}" "${ASR_HAL}" "${ASR_FIXED_GENERATED_DIR}")
target_sources(sherpa-onnx-core PRIVATE
  "${ASR_OP}/fixed_projection_op.cc" "${ASR_HAL}/job_planner.cc")

add_library(asr-sherpa-fixed-decode STATIC
  "${ASR_RUNTIME}/sherpa_adapter.cc" "${ASR_RUNTIME}/inference_worker.cc"
  "${ASR_ROOT}/ps/app/audio/wave_queue.cc")
target_include_directories(asr-sherpa-fixed-decode PUBLIC
  "${ASR_RUNTIME}" "${ASR_ROOT}/ps/app/audio" "${ASR_ROOT}/ps/include")
target_include_directories(asr-sherpa-fixed-decode PRIVATE "${PROJECT_SOURCE_DIR}"
  "${ONNXRUNTIME_DIR}/include")
target_link_libraries(asr-sherpa-fixed-decode PRIVATE sherpa-onnx-core)

add_executable(asr-sherpa-fixed-decode-replay
  "${ASR_ROOT}/tests/ps_only/runtime/test_sherpa_fixed_decode.cc"
  "${ASR_HAL}/host_projection_backend.cc")
target_include_directories(asr-sherpa-fixed-decode-replay PRIVATE
  "${ASR_HAL}" "${ASR_FIXED_GENERATED_DIR}")
target_link_libraries(asr-sherpa-fixed-decode-replay PRIVATE asr-sherpa-fixed-decode)

add_executable(asr-sherpa-file "${ASR_RUNTIME}/sherpa_file_main.cc"
  "${ASR_HAL}/host_projection_backend.cc")
target_include_directories(asr-sherpa-file PRIVATE "${ASR_HAL}" "${ASR_FIXED_GENERATED_DIR}")
target_link_libraries(asr-sherpa-file PRIVATE asr-sherpa-fixed-decode nlohmann_json::nlohmann_json)
option(ASR_ENABLE_W0_FFN3 "Enable the explicitly requested Linux W0 FFN3 file-inference mode" OFF)
if(ASR_ENABLE_W0_FFN3)
  if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
    message(FATAL_ERROR "W0 FFN3 runtime requires a Linux target")
  endif()
  if(ASR_ENABLE_NAVIGATOR_HYBRID)
    message(FATAL_ERROR "W0 FFN3 and legacy Navigator HYBRID cannot share a runtime build")
  endif()
  if(NOT ASR_MATRIX_JOB_GENERATED_DIR OR
     NOT EXISTS "${ASR_MATRIX_JOB_GENERATED_DIR}/matrix_job_nodes.inc")
    message(FATAL_ERROR "W0 FFN3 requires generated matrix_job_nodes.inc")
  endif()
  target_compile_definitions(sherpa-onnx-core PRIVATE ASR_MATRIX_HOST_DEV)
  target_include_directories(sherpa-onnx-core PRIVATE
    "${ASR_HAL}" "${ASR_ROOT}/ps/driver" "${ASR_ROOT}/ps/include"
    "${ASR_OP}" "${ASR_MATRIX_JOB_GENERATED_DIR}")
  target_sources(sherpa-onnx-core PRIVATE
    "${ASR_HAL}/matrix_job_backend.cc"
    "${ASR_HAL}/linux_ffn3_matrix_port.cc"
    "${ASR_HAL}/linux_ffn3_fd.cc")
  target_compile_definitions(asr-sherpa-file PRIVATE ASR_ENABLE_W0_FFN3_MODE)
  target_include_directories(asr-sherpa-file PRIVATE
    "${ASR_OP}" "${ASR_ROOT}/ps/driver")
endif()
option(ASR_ENABLE_W3_FFN3 "Enable the explicitly requested Linux W3 FFN3 file-inference mode" OFF)
if(ASR_ENABLE_W3_FFN3)
  if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
    message(FATAL_ERROR "W3 FFN3 runtime requires a Linux target")
  endif()
  if(ASR_ENABLE_W0_FFN3 OR ASR_ENABLE_NAVIGATOR_HYBRID)
    message(FATAL_ERROR "W3 FFN3, W0 FFN3, and legacy Navigator HYBRID require separate builds")
  endif()
  if(NOT ASR_MATRIX_JOB_GENERATED_DIR OR
     NOT EXISTS "${ASR_MATRIX_JOB_GENERATED_DIR}/matrix_job_nodes.inc")
    message(FATAL_ERROR "W3 FFN3 requires generated matrix_job_nodes.inc")
  endif()
  target_compile_definitions(sherpa-onnx-core PRIVATE ASR_MATRIX_HOST_DEV)
  target_include_directories(sherpa-onnx-core PRIVATE
    "${ASR_HAL}" "${ASR_ROOT}/ps/driver" "${ASR_ROOT}/ps/include"
    "${ASR_OP}" "${ASR_MATRIX_JOB_GENERATED_DIR}")
  target_sources(sherpa-onnx-core PRIVATE
    "${ASR_HAL}/matrix_job_backend.cc"
    "${ASR_HAL}/linux_ffn3_matrix_port.cc"
    "${ASR_HAL}/linux_w3_ffn3_fd.cc")
  target_compile_definitions(asr-sherpa-file PRIVATE ASR_ENABLE_W3_FFN3_MODE)
  target_include_directories(asr-sherpa-file PRIVATE
    "${ASR_HAL}" "${ASR_OP}" "${ASR_ROOT}/ps/driver" "${ASR_ROOT}/ps/include")
endif()
option(ASR_ENABLE_NAVIGATOR_HYBRID "Enable the Navigator Linux projection executor" OFF)
if(ASR_ENABLE_NAVIGATOR_HYBRID)
  if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
    message(FATAL_ERROR "Navigator HYBRID requires a Linux target")
  endif()
  target_compile_definitions(asr-sherpa-file PRIVATE ASR_LINUX_PROJECTION_EXEC)
  target_sources(asr-sherpa-file PRIVATE "${ASR_HAL}/linux_projection_backend.cc")
endif()
if(WIN32)
  # sherpa's model path converter expects UTF-8 and its token stream uses the
  # narrow CRT. Keep argv and file paths consistent across both entry points.
  enable_language(RC)
  set(asr_file_manifest "${CMAKE_CURRENT_BINARY_DIR}/asr-sherpa-file.exe.manifest")
  set(asr_file_resources "${CMAKE_CURRENT_BINARY_DIR}/asr-sherpa-file.rc")
  file(GENERATE OUTPUT "${asr_file_manifest}" CONTENT [=[<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="ASR.SherpaFile" version="1.0.0.0" processorArchitecture="*"/>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <activeCodePage xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings">UTF-8</activeCodePage>
    </windowsSettings>
  </application>
</assembly>
]=])
  file(GENERATE OUTPUT "${asr_file_resources}" CONTENT "1 24 \"${asr_file_manifest}\"\n")
  set_source_files_properties("${asr_file_resources}" PROPERTIES OBJECT_DEPENDS "${asr_file_manifest}")
  target_sources(asr-sherpa-file PRIVATE "${asr_file_resources}")
endif()
if(MINGW)
  target_link_options(asr-sherpa-fixed-decode-replay PRIVATE -static)
  target_link_options(asr-sherpa-file PRIVATE -static)
endif()
