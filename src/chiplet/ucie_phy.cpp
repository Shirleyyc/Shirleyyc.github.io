#include "ucie_phy.hpp"

#include <set>
#include <sstream>
#include <stdexcept>

#include "globals.hpp"
#include "ucie_trace.hpp"

namespace {

void ThrowPhyError(const std::string & owner_name, const std::string & message)
{
  std::ostringstream err;
  err << owner_name << ": " << message;
  throw std::runtime_error(err.str());
}

void LogWatchUcieEvent(const std::string & owner_name, const UcieFlit * flit, const std::string & action)
{
  if(!gWatchOut || !flit || !flit->watch) {
    return;
  }
  *gWatchOut << GetSimTime() << " | " << owner_name << " | "
             << action
             << " ucie_payload=" << flit->OriginalPayloadSize()
             << " padding=" << flit->padding_flits
             << " payload_flits=" << flit->PayloadDebugString()
             << " src_router=" << flit->source_router
             << " dst_router=" << flit->dest_router
             << " first_enqueue=" << flit->first_enqueue_time
             << " pack_start=" << flit->pack_start_time
             << " serialize_start=" << flit->serialize_start_time
             << " serialize_done=" << flit->serialize_done_time
             << " send_time=" << flit->send_time
             << " channel_arrive=" << flit->channel_arrive_time
             << " unpack_done=" << flit->unpack_done_time
             << std::endl;
}

} // namespace

UciePhyTxPipeline::UciePhyTxPipeline(const std::string & owner_name,
                                     int serialization_cycles, int serdes_ratio)
  : _owner_name(owner_name),
    _serialization_cycles(serialization_cycles),
    _serdes_ratio(serdes_ratio)
{
}

UciePhyTxPipeline::~UciePhyTxPipeline()
{
  _FreeInternalState();
}

void UciePhyTxPipeline::SetOwnerName(const std::string & owner_name)
{
  _owner_name = owner_name;
}

bool UciePhyTxPipeline::CanAcceptTxFlit() const
{
  return _active.flit == 0;
}

void UciePhyTxPipeline::StartSerialization(UcieFlit * flit)
{
  if(!flit) {
    return;
  }
  if(!CanAcceptTxFlit()) {
    ThrowPhyError(_owner_name, "PHY serializer is busy.");
  }

  flit->serialize_start_time = GetSimTime();
  flit->phy_entry_time = GetSimTime();
  UcieTrace::PhyEntry(_owner_name, flit);
  _active.flit = flit;
  _active.ready_time = GetSimTime() + _serialization_cycles;
  LogWatchUcieEvent(_owner_name, flit, "serialize_start");
}

void UciePhyTxPipeline::Advance()
{
  if(!_active.flit) {
    return;
  }
  if(_active.ready_time > GetSimTime()) {
    return;
  }

  _active.flit->serialize_done_time = GetSimTime();
  LogWatchUcieEvent(_owner_name, _active.flit, "serialize_done");
  for(int beat = 0; beat < _serdes_ratio; ++beat) {
    _ready_queue.push_back(new UciePhyBeat(_active.flit, beat, _serdes_ratio));
  }
  _active.flit = 0;
  _active.ready_time = -1;
}

bool UciePhyTxPipeline::HasReadyBeat() const
{
  return !_ready_queue.empty();
}

const UciePhyBeat * UciePhyTxPipeline::PeekReadyBeat() const
{
  if(_ready_queue.empty()) {
    return 0;
  }
  return _ready_queue.front();
}

UciePhyBeat * UciePhyTxPipeline::PopReadyBeat()
{
  if(_ready_queue.empty()) {
    return 0;
  }
  UciePhyBeat * flit = _ready_queue.front();
  _ready_queue.pop_front();
  return flit;
}

bool UciePhyTxPipeline::IsSerializing() const
{
  return _active.flit != 0;
}

int UciePhyTxPipeline::CurrentReadyQueueOccupancy() const
{
  return static_cast<int>(_ready_queue.size());
}

void UciePhyTxPipeline::_FreeInternalState()
{
  if(_active.flit) {
    delete _active.flit;
    _active.flit = 0;
  }
  std::set<UcieFlit *> freed_flits;
  while(!_ready_queue.empty()) {
    UciePhyBeat * beat = _ready_queue.front();
    if(beat && beat->parent_flit &&
       (freed_flits.insert(beat->parent_flit).second)) {
      delete beat->parent_flit;
    }
    delete beat;
    _ready_queue.pop_front();
  }
}
