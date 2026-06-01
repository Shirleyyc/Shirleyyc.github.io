#include "ucie.hpp"

#include <cassert>
#include <cmath>
#include <sstream>

#include "globals.hpp"

namespace {

void LogWatchBeatChannelEvent(const UciePhyBeatChannel * channel, const UciePhyBeat * beat,
                              const std::string & action)
{
  if(!gWatchOut || !beat || !beat->parent_flit || !beat->parent_flit->watch) {
    return;
  }
  const UcieFlit * flit = beat->parent_flit;
  *gWatchOut << GetSimTime() << " | " << channel->FullName() << " | "
             << action
             << " beat=" << beat->beat_index << "/" << (beat->beat_count - 1)
             << " ucie_payload=" << flit->OriginalPayloadSize()
             << " padding=" << flit->padding_flits
             << " payload_flits=" << flit->PayloadDebugString()
             << " src_router=" << flit->source_router
             << " dst_router=" << flit->dest_router
             << " send_time=" << flit->send_time
             << std::endl;
}

} // namespace

UcieFlit::UcieFlit(int source_router, int dest_router)
  : source_router(source_router),
    dest_router(dest_router),
    id(-1),
    source_chiplet(-1),
    dest_chiplet(-1),
    cl(-1),
    padding_flits(0),
    pack_accumulator_entry_time(-1),
    pack_emit_time(-1),
    scheduler_enqueue_time(-1),
    scheduler_grant_time(-1),
    phy_entry_time(-1),
    rx_reassembly_entry_time(-1),
    rx_reassembly_output_time(-1),
    rxq_enqueue_time(-1),
    rxq_dequeue_time(-1),
    first_enqueue_time(-1),
    pack_start_time(-1),
    serialize_start_time(-1),
    serialize_done_time(-1),
    send_time(-1),
    channel_arrive_time(-1),
    deserialize_done_time(-1),
    unpack_done_time(-1),
    watch(false),
    _front(0)
{
}

void UcieFlit::AddPayload(Flit * flit)
{
  assert(flit);
  _payload.push_back(flit);
}

bool UcieFlit::Empty() const
{
  return _front >= static_cast<int>(_payload.size());
}

Flit * UcieFlit::Front() const
{
  assert(!Empty());
  return _payload[_front];
}

Flit * UcieFlit::PayloadAt(int index) const
{
  assert((index >= 0) && (index < static_cast<int>(_payload.size())));
  return _payload[index];
}

void UcieFlit::PopFront()
{
  assert(!Empty());
  ++_front;
}

int UcieFlit::PayloadSize() const
{
  return static_cast<int>(_payload.size()) - _front;
}

int UcieFlit::OriginalPayloadSize() const
{
  return static_cast<int>(_payload.size());
}

std::string UcieFlit::PayloadDebugString() const
{
  std::ostringstream os;
  os << "[";
  for(size_t i = 0; i < _payload.size(); ++i) {
    if(i > 0) {
      os << ",";
    }
    const Flit * flit = _payload[i];
    assert(flit);
    os << "f" << flit->id << ":p" << flit->pid;
  }
  os << "]";
  return os.str();
}

UcieFlowControl::UcieFlowControl(bool valid_window, int free_slots)
  : valid_window(valid_window), free_slots(free_slots)
{
}

UcieFlowControl::UcieFlowControl(bool valid_window, int free_slots,
                                 const std::vector<int> & class_ready,
                                 const std::vector<int> & free_slots_by_class)
  : valid_window(valid_window),
    free_slots(free_slots),
    class_ready(class_ready),
    free_slots_by_class(free_slots_by_class)
{
}

UciePhyBeat::UciePhyBeat(UcieFlit * parent_flit, int beat_index, int beat_count)
  : parent_flit(parent_flit), beat_index(beat_index), beat_count(beat_count)
{
}

bool UciePhyBeat::IsHead() const
{
  return beat_index == 0;
}

bool UciePhyBeat::IsTail() const
{
  return beat_index == (beat_count - 1);
}

UciePhyBeatChannel::UciePhyBeatChannel(Module * parent, const std::string & name)
  : TimedModule(parent, name), _delay(1), _beats_per_cycle(1.0), _lane_budget(0.0)
{
}

UciePhyBeatChannel::~UciePhyBeatChannel()
{
  _FreeInternalState();
}

void UciePhyBeatChannel::SetLatency(int cycles)
{
  if(cycles <= 0) {
    Error("Channel must have positive delay.");
  }
  _delay = cycles;
}

void UciePhyBeatChannel::SetLaneWidth(double beats_per_cycle)
{
  if(beats_per_cycle <= 0.0) {
    Error("UciePhyBeatChannel must have positive lane width.");
  }
  _beats_per_cycle = beats_per_cycle;
}

void UciePhyBeatChannel::Send(UciePhyBeat * data)
{
  if(data) {
    _input_queue.push_back(data);
  }
}

UciePhyBeat * UciePhyBeatChannel::Receive()
{
  if(_output_queue.empty()) {
    return 0;
  }
  UciePhyBeat * beat = _output_queue.front();
  _output_queue.pop_front();
  return beat;
}

void UciePhyBeatChannel::ReadInputs()
{
  if(_input_queue.empty()) {
    _lane_budget = 0.0;
    return;
  }

  _lane_budget += _beats_per_cycle;
  int beat_budget = static_cast<int>(floor(_lane_budget));
  while((beat_budget > 0) && !_input_queue.empty()) {
    LogWatchBeatChannelEvent(this, _input_queue.front(), "launch_beat");
    _wait_queue.push(std::make_pair(GetSimTime() + _delay - 1, _input_queue.front()));
    _input_queue.pop_front();
    --beat_budget;
    _lane_budget -= 1.0;
  }
}

void UciePhyBeatChannel::WriteOutputs()
{
  while(!_wait_queue.empty()) {
    std::pair<int, UciePhyBeat *> const & item = _wait_queue.front();
    int const & time = item.first;
    if(GetSimTime() < time) {
      break;
    }
    assert(GetSimTime() == time);
    LogWatchBeatChannelEvent(this, item.second, "arrive_beat");
    _output_queue.push_back(item.second);
    _wait_queue.pop();
  }
}

void UciePhyBeatChannel::_FreeInternalState()
{
  while(!_input_queue.empty()) {
    delete _input_queue.front();
    _input_queue.pop_front();
  }
  while(!_output_queue.empty()) {
    delete _output_queue.front();
    _output_queue.pop_front();
  }
  while(!_wait_queue.empty()) {
    delete _wait_queue.front().second;
    _wait_queue.pop();
  }
}
