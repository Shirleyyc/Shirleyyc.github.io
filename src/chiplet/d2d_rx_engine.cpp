#include "d2d_rx_engine.hpp"

#include <cassert>
#include <algorithm>
#include <limits>
#include <sstream>
#include <stdexcept>

#include "globals.hpp"
#include "routefunc.hpp"
#include "ucie_trace.hpp"

namespace {

void ThrowEngineError(const std::string & owner_name, const std::string & message)
{
  std::ostringstream err;
  err << owner_name << ": " << message;
  throw std::runtime_error(err.str());
}

void LogWatchFlitEvent(const std::string & owner_name, const Flit * flit, const std::string & action)
{
  if(!gWatchOut || !flit || !flit->watch) {
    return;
  }
  *gWatchOut << GetSimTime() << " | " << owner_name << " | "
             << action
             << " flit=" << flit->id
             << " pid=" << flit->pid
             << " vc=" << flit->vc
             << " src=" << flit->src
             << " dst=" << flit->dest
             << std::endl;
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
             << " send_time=" << flit->send_time
             << " channel_arrive=" << flit->channel_arrive_time
             << " deserialize_done=" << flit->deserialize_done_time
             << " unpack_done=" << flit->unpack_done_time
             << std::endl;
}

void LogWatchBeatEvent(const std::string & owner_name, const UciePhyBeat * beat, const std::string & action)
{
  if(!gWatchOut || !beat || !beat->parent_flit || !beat->parent_flit->watch) {
    return;
  }
  const UcieFlit * flit = beat->parent_flit;
  *gWatchOut << GetSimTime() << " | " << owner_name << " | "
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

D2DRxEngine::D2DRxEngine(const std::string & owner_name, int num_classes,
                         int num_vcs, int router_vc_capacity,
                         int ucie_rxq_size, int ucie_deserialize_cycles,
                         const std::vector<int> & ucie_unpack_delay_by_class, int serdes_ratio,
                         const std::vector<int> & class_priority,
                         const std::vector<int> & high_watermark,
                         const std::vector<int> & low_watermark,
                         int reinject_interval, double reinject_rate)
  : _owner_name(owner_name),
    _num_classes(num_classes),
    _num_vcs(num_vcs),
    _ucie_rxq_size(ucie_rxq_size),
    _ucie_deserialize_cycles(ucie_deserialize_cycles),
    _ucie_unpack_delay_by_class(ucie_unpack_delay_by_class),
    _serdes_ratio(serdes_ratio),
    _rr_next_reinject_class(0),
    _rr_next_local_vc(0),
    _ucie_reinject_interval(std::max(1, reinject_interval)),
    _next_reinject_time(0),
    _ucie_reinject_rate(std::max(0.0, reinject_rate)),
    _reinject_tokens(1.0),
    _last_reinject_token_time(0),
    _wait_for_tail_credit(false),
    _router_vc_capacity(router_vc_capacity),
    _class_priority(class_priority),
    _rxq_high_watermark(high_watermark),
    _rxq_low_watermark(low_watermark),
    _class_ready(_num_classes, 1),
    _ready_off_start_time(_num_classes, -1),
    _overshoot_after_ready_off(_num_classes, 0),
    _max_overshoot_after_ready_off(_num_classes, 0),
    _rxq_release_count(_num_classes, 0),
    _rx_frontend_stall_cycles(_num_classes, 0),
    _demux_blocked_cycles(_num_classes, 0),
    _hol_blocked_cycles(_num_classes, 0),
    _local_rx_vc_credits(_num_vcs, router_vc_capacity),
    _local_vc_owner_pid(_num_vcs, -1),
    _local_vc_tail_sent(_num_vcs, false),
    _rxq(_num_classes)
{
  if(_class_priority.empty()) {
    _class_priority.push_back(0);
  }
  _class_priority.resize(_num_classes, _class_priority.back());
  if(_rxq_high_watermark.empty()) {
    _rxq_high_watermark.push_back(std::max(1, ucie_rxq_size - serdes_ratio));
  }
  _rxq_high_watermark.resize(_num_classes, _rxq_high_watermark.back());
  if(_rxq_low_watermark.empty()) {
    _rxq_low_watermark.push_back(std::max(0, _rxq_high_watermark[0] - 1));
  }
  _rxq_low_watermark.resize(_num_classes, _rxq_low_watermark.back());
  if(_ucie_unpack_delay_by_class.empty()) {
    _ucie_unpack_delay_by_class.push_back(0);
  }
  _ucie_unpack_delay_by_class.resize(_num_classes, _ucie_unpack_delay_by_class.back());
  for(int cl = 0; cl < _num_classes; ++cl) {
    _ucie_unpack_delay_by_class[cl] = std::max(0, _ucie_unpack_delay_by_class[cl]);
  }
}

D2DRxEngine::~D2DRxEngine()
{
  _FreeInternalState();
}

void D2DRxEngine::SetOwnerName(const std::string & owner_name)
{
  _owner_name = owner_name;
}

void D2DRxEngine::_FreeInternalState()
{
  if(_reassembly.flit) {
    delete _reassembly.flit;
    _reassembly.flit = 0;
  }
  while(!_deserialize_queue.empty()) {
    delete _deserialize_queue.front().flit;
    _deserialize_queue.pop_front();
  }
  for(int cl = 0; cl < _num_classes; ++cl) {
    while(!_rxq[cl].empty()) {
      delete _rxq[cl].front().flit;
      _rxq[cl].pop_front();
    }
  }
}

void D2DRxEngine::AcceptRemoteBeat(UciePhyBeat * beat)
{
  if(!beat) {
    return;
  }

  UcieFlit * flit = beat->parent_flit;
  if(!flit) {
    delete beat;
    return;
  }

  if(beat->IsHead()) {
    UcieTrace::ReassemblyEntry(_owner_name, flit);
    flit->rx_reassembly_entry_time = GetSimTime();
    if(_reassembly.flit) {
      delete beat;
      ThrowEngineError(_owner_name, "Received overlapping UCIe beat trains.");
    }
    _reassembly.flit = flit;
    _reassembly.beats_received = 1;
    _reassembly.beat_count = beat->beat_count;
  } else {
    if((_reassembly.flit != flit) || (_reassembly.beats_received <= 0)) {
      delete beat;
      ThrowEngineError(_owner_name, "Received out-of-order UCIe PHY beat.");
    }
    ++_reassembly.beats_received;
  }

  LogWatchBeatEvent(_owner_name, beat, "recv_beat");

  if(beat->IsTail()) {
    if((_reassembly.beats_received != _reassembly.beat_count) ||
       (_reassembly.beat_count != _serdes_ratio)) {
      delete beat;
      ThrowEngineError(_owner_name, "Malformed UCIe PHY beat train.");
    }

    DeserializeEntry entry;
    entry.flit = flit;
    flit->channel_arrive_time = GetSimTime();
    entry.ready_time = GetSimTime() + _ucie_deserialize_cycles;
    _deserialize_queue.push_back(entry);
    LogWatchUcieEvent(_owner_name, flit, "reassemble_ucie");
    LogWatchUcieEvent(_owner_name, flit, "receive_ucie");
    flit->rx_reassembly_output_time = GetSimTime();
    UcieTrace::ReassemblyOutput(_owner_name, flit);

    _reassembly.flit = 0;
    _reassembly.beats_received = 0;
    _reassembly.beat_count = 0;
  }

  delete beat;
}

void D2DRxEngine::AdvanceDeserialize()
{
  while(!_deserialize_queue.empty()) {
    DeserializeEntry & entry = _deserialize_queue.front();
    if(entry.ready_time > GetSimTime()) {
      break;
    }

    int cl = entry.flit->cl;
    if((cl < 0) || (cl >= _num_classes)) {
      ThrowEngineError(_owner_name, "D2D RX received UCIe flit with invalid class.");
    }
    if(_RxqOccupancy(cl) >= _ucie_rxq_size) {
      ++_demux_blocked_cycles[cl];
      ++_hol_blocked_cycles[cl];
      UcieTrace::CountHolBlock();
      UcieTrace::RxqEvent(_owner_name, "hol_block_rxq_full", cl, entry.flit->id,
                          _RxqOccupancy(cl), _overshoot_after_ready_off[cl]);
      break;
    }

    RxBufferEntry rx_entry;
    rx_entry.flit = entry.flit;
    rx_entry.ready_time = GetSimTime() + _ucie_unpack_delay_by_class[cl];
    rx_entry.flit->deserialize_done_time = GetSimTime();
    rx_entry.flit->unpack_done_time = rx_entry.ready_time;
    rx_entry.flit->rxq_enqueue_time = GetSimTime();
    _rxq[cl].push_back(rx_entry);
    if(_class_ready[cl] == 0) {
      ++_overshoot_after_ready_off[cl];
      _max_overshoot_after_ready_off[cl] =
        std::max(_max_overshoot_after_ready_off[cl], _overshoot_after_ready_off[cl]);
    }
    UcieTrace::RxqEnqueue(_owner_name, rx_entry.flit, _RxqOccupancy(cl),
                          _class_ready[cl] == 0, _overshoot_after_ready_off[cl]);
    LogWatchUcieEvent(_owner_name, rx_entry.flit, "deserialize_done");
    _deserialize_queue.pop_front();
  }
}

void D2DRxEngine::AcceptLocalCredit(Credit * credit)
{
  if(!credit) {
    return;
  }

  for(std::set<int>::const_iterator it = credit->vc.begin(); it != credit->vc.end(); ++it) {
    int vc = *it;
    assert((vc >= 0) && (vc < _num_vcs));
    ++_local_rx_vc_credits[vc];
    if(_local_rx_vc_credits[vc] > _router_vc_capacity) {
      _local_rx_vc_credits[vc] = _router_vc_capacity;
    }
    if(_wait_for_tail_credit &&
       _local_vc_tail_sent[vc] &&
       (_local_rx_vc_credits[vc] >= _router_vc_capacity)) {
      _local_vc_owner_pid[vc] = -1;
      _local_vc_tail_sent[vc] = false;
    }
  }
  credit->Free();
}

Flit * D2DRxEngine::TryPopLocalFlit()
{
  int now = GetSimTime();
  if(_ucie_reinject_rate < 1.0) {
    int elapsed = std::max(0, now - _last_reinject_token_time);
    if(elapsed > 0) {
      _reinject_tokens = std::min(16.0, _reinject_tokens + elapsed * _ucie_reinject_rate);
      _last_reinject_token_time = now;
    }
    if(_reinject_tokens < 1.0) {
      return 0;
    }
  }
  if(GetSimTime() < _next_reinject_time) {
    return 0;
  }

  int selected_cl = _SelectReinjectClass();
  if(selected_cl < 0) {
    return 0;
  }

  RxBufferEntry & entry = _rxq[selected_cl].front();
  if(entry.ready_time > GetSimTime()) {
    return 0;
  }

  UcieFlit * wrapper = entry.flit;
  Flit * flit = wrapper->Front();
  UcieTrace::ReinjectionRequest(_owner_name, flit);
  int local_vc = _ResolveLocalInputVc(flit);
  if(local_vc < 0) {
    return 0;
  }

  int remote_vc = flit->vc;
  flit->vc = local_vc;
  --_local_rx_vc_credits[local_vc];
  UcieTrace::UnpackOutput(_owner_name, flit);
  UcieTrace::ReinjectionAccept(_owner_name, flit);
  if(flit->watch && (remote_vc != local_vc)) {
    *gWatchOut << GetSimTime() << " | " << _owner_name << " | "
               << "remap_local_input_vc flit=" << flit->id
               << " pid=" << flit->pid
               << " remote_vc=" << remote_vc
               << " local_vc=" << local_vc
               << std::endl;
  }
  LogWatchFlitEvent(_owner_name, flit, "deliver_local");
  wrapper->PopFront();
  _ReleaseLocalInputVcIfDone(flit, local_vc);

  if(wrapper->Empty()) {
    wrapper->rxq_dequeue_time = GetSimTime();
    UcieTrace::RxqDequeue(_owner_name, wrapper, selected_cl, std::max(0, _RxqOccupancy(selected_cl) - 1));
    delete wrapper;
    _rxq[selected_cl].pop_front();
  }
  ++_rxq_release_count[selected_cl];
  _rr_next_reinject_class = (selected_cl + 1) % _num_classes;
  _next_reinject_time = GetSimTime() + _ucie_reinject_interval;
  if(_ucie_reinject_rate < 1.0) {
    _reinject_tokens = std::max(0.0, _reinject_tokens - 1.0);
  }
  return flit;
}

int D2DRxEngine::_RxqOccupancy(int cl) const
{
  assert((cl >= 0) && (cl < _num_classes));
  return static_cast<int>(_rxq[cl].size());
}

int D2DRxEngine::_PendingRxqOccupancy(int cl) const
{
  assert((cl >= 0) && (cl < _num_classes));
  int pending = 0;
  if(_reassembly.flit && (_reassembly.flit->cl == cl)) {
    ++pending;
  }
  for(std::deque<DeserializeEntry>::const_iterator it = _deserialize_queue.begin();
      it != _deserialize_queue.end(); ++it) {
    if(it->flit && (it->flit->cl == cl)) {
      ++pending;
    }
  }
  return pending;
}

int D2DRxEngine::_ReservedRxqOccupancy(int cl) const
{
  return _RxqOccupancy(cl) + _PendingRxqOccupancy(cl);
}

bool D2DRxEngine::_CanReinjectFrontFlit(const Flit * flit) const
{
  assert(flit);
  std::map<int, int>::const_iterator binding = _packet_local_vc.find(flit->pid);
  if(binding != _packet_local_vc.end()) {
    int local_vc = binding->second;
    assert((local_vc >= 0) && (local_vc < _num_vcs));
    return _local_rx_vc_credits[local_vc] > 0;
  }

  if(!flit->head) {
    return false;
  }

  return _SelectLocalInputVcForHead(flit) >= 0;
}

void D2DRxEngine::_LocalInputVcRangeForFlit(const Flit * flit, int * vc_start, int * vc_end) const
{
  assert(flit);
  assert(vc_start && vc_end);

  int start = 0;
  int end = _num_vcs - 1;
  if(flit->type == Flit::READ_REQUEST) {
    start = gReadReqBeginVC;
    end = gReadReqEndVC;
  } else if(flit->type == Flit::WRITE_REQUEST) {
    start = gWriteReqBeginVC;
    end = gWriteReqEndVC;
  } else if(flit->type == Flit::READ_REPLY) {
    start = gReadReplyBeginVC;
    end = gReadReplyEndVC;
  } else if(flit->type == Flit::WRITE_REPLY) {
    start = gWriteReplyBeginVC;
    end = gWriteReplyEndVC;
  }

  start = std::max(0, start);
  end = std::min(_num_vcs - 1, end);
  if(start > end) {
    start = 0;
    end = _num_vcs - 1;
  }

  *vc_start = start;
  *vc_end = end;
}

int D2DRxEngine::_SelectLocalInputVcForHead(const Flit * flit) const
{
  assert(flit && flit->head);
  int vc_start = 0;
  int vc_end = _num_vcs - 1;
  _LocalInputVcRangeForFlit(flit, &vc_start, &vc_end);
  int vc_count = vc_end - vc_start + 1;
  int base = ((_rr_next_local_vc >= vc_start) && (_rr_next_local_vc <= vc_end)) ?
    _rr_next_local_vc : vc_start;

  for(int offset = 0; offset < vc_count; ++offset) {
    int vc = vc_start + ((base - vc_start + offset) % vc_count);
    if((_local_vc_owner_pid[vc] < 0) && (_local_rx_vc_credits[vc] > 0)) {
      return vc;
    }
  }
  return -1;
}

int D2DRxEngine::_ResolveLocalInputVc(Flit * flit)
{
  assert(flit);
  std::map<int, int>::const_iterator binding = _packet_local_vc.find(flit->pid);
  if(binding != _packet_local_vc.end()) {
    int local_vc = binding->second;
    assert((local_vc >= 0) && (local_vc < _num_vcs));
    if(_local_rx_vc_credits[local_vc] <= 0) {
      return -1;
    }
    return local_vc;
  }

  if(!flit->head) {
    ThrowEngineError(_owner_name, "D2D RX tried to reinject a non-head flit without a local VC binding.");
  }

  int local_vc = _SelectLocalInputVcForHead(flit);
  if(local_vc < 0) {
    return -1;
  }

  _packet_local_vc[flit->pid] = local_vc;
  _local_vc_owner_pid[local_vc] = flit->pid;
  _local_vc_tail_sent[local_vc] = false;
  int vc_start = 0;
  int vc_end = _num_vcs - 1;
  _LocalInputVcRangeForFlit(flit, &vc_start, &vc_end);
  _rr_next_local_vc = (local_vc >= vc_end) ? vc_start : (local_vc + 1);
  return local_vc;
}

void D2DRxEngine::_ReleaseLocalInputVcIfDone(const Flit * flit, int local_vc)
{
  assert(flit);
  assert((local_vc >= 0) && (local_vc < _num_vcs));
  if(!flit->tail) {
    return;
  }

  _packet_local_vc.erase(flit->pid);
  _local_vc_tail_sent[local_vc] = true;
  if(!_wait_for_tail_credit) {
    _local_vc_owner_pid[local_vc] = -1;
    _local_vc_tail_sent[local_vc] = false;
  }
}

int D2DRxEngine::_SelectReinjectClass() const
{
  int selected_cl = -1;
  int selected_priority = std::numeric_limits<int>::min();

  for(int offset = 0; offset < _num_classes; ++offset) {
    int cl = (_rr_next_reinject_class + offset) % _num_classes;
    if(_rxq[cl].empty()) {
      continue;
    }
    const RxBufferEntry & entry = _rxq[cl].front();
    if(entry.ready_time > GetSimTime()) {
      continue;
    }
    UcieFlit * wrapper = entry.flit;
    assert(wrapper && !wrapper->Empty());
    Flit * flit = wrapper->Front();
    if(!_CanReinjectFrontFlit(flit)) {
      continue;
    }
    int priority = _class_priority[cl];
    if((selected_cl < 0) || (priority > selected_priority)) {
      selected_cl = cl;
      selected_priority = priority;
    }
  }

  return selected_cl;
}

int D2DRxEngine::CurrentRxBufferOccupancy() const
{
  int total = (_reassembly.flit ? 1 : 0) + static_cast<int>(_deserialize_queue.size());
  for(int cl = 0; cl < _num_classes; ++cl) {
    total += _RxqOccupancy(cl);
  }
  return total;
}

int D2DRxEngine::CurrentFreeSlots() const
{
  int free_slots = 0;
  for(int cl = 0; cl < _num_classes; ++cl) {
    free_slots += std::max(0, _ucie_rxq_size - _ReservedRxqOccupancy(cl));
  }
  return free_slots;
}

std::vector<int> D2DRxEngine::CurrentFreeSlotsByClass() const
{
  std::vector<int> free_slots(_num_classes, 0);
  for(int cl = 0; cl < _num_classes; ++cl) {
    free_slots[cl] = std::max(0, _ucie_rxq_size - _ReservedRxqOccupancy(cl));
  }
  return free_slots;
}

std::vector<int> D2DRxEngine::CurrentReadyByClass() const
{
  return _class_ready;
}

std::vector<int> D2DRxEngine::CurrentRxqOccupancyByClass() const
{
  std::vector<int> occupancy(_num_classes, 0);
  for(int cl = 0; cl < _num_classes; ++cl) {
    occupancy[cl] = _RxqOccupancy(cl);
  }
  return occupancy;
}

std::vector<int> D2DRxEngine::CurrentReleaseCountByClass() const
{
  return _rxq_release_count;
}

std::vector<int> D2DRxEngine::CurrentFrontendStallByClass() const
{
  return _rx_frontend_stall_cycles;
}

std::vector<int> D2DRxEngine::CurrentDemuxBlockedByClass() const
{
  return _demux_blocked_cycles;
}

std::vector<int> D2DRxEngine::CurrentHolBlockedByClass() const
{
  return _hol_blocked_cycles;
}

void D2DRxEngine::UpdateReadyState(const std::string & adapter_name, int feedback_delay)
{
  for(int cl = 0; cl < _num_classes; ++cl) {
    int occ = _ReservedRxqOccupancy(cl);
    if((_class_ready[cl] != 0) && (occ >= _rxq_high_watermark[cl])) {
      _class_ready[cl] = 0;
      _ready_off_start_time[cl] = GetSimTime();
      _overshoot_after_ready_off[cl] = 0;
      UcieTrace::ReadyEvent(adapter_name, cl, 0, occ, GetSimTime(),
                            GetSimTime(), GetSimTime() + feedback_delay, 0, 0);
    } else if((_class_ready[cl] == 0) && (occ <= _rxq_low_watermark[cl])) {
      _class_ready[cl] = 1;
      int duration = (_ready_off_start_time[cl] >= 0) ?
        (GetSimTime() - _ready_off_start_time[cl]) : 0;
      UcieTrace::AddReadyOffDuration(duration);
      UcieTrace::ReadyEvent(adapter_name, cl, 1, occ, GetSimTime(),
                            GetSimTime(), GetSimTime() + feedback_delay,
                            duration, _overshoot_after_ready_off[cl]);
      _ready_off_start_time[cl] = -1;
      _overshoot_after_ready_off[cl] = 0;
    }
  }
}
