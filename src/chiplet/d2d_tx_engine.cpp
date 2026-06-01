#include "d2d_tx_engine.hpp"

#include <cassert>
#include <limits>
#include <sstream>
#include <stdexcept>

#include "globals.hpp"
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
             << std::endl;
}

} // namespace

D2DTxEngine::D2DTxEngine(const std::string & owner_name, int local_router_id, int remote_router_id,
                         int num_classes, int num_vcs,
                         int ucie_flit_payload, int ucie_pack_size,
                         int ucie_pack_timeout, int ucie_class_buffer_capacity,
                         int ucie_pack_delay,
                         const std::vector<int> & class_priority,
                         bool strict_scheduler_enabled)
  : _owner_name(owner_name),
    _local_router_id(local_router_id),
    _remote_router_id(remote_router_id),
    _num_classes(num_classes),
    _num_vcs(num_vcs),
    _ucie_flit_payload(ucie_flit_payload),
    _ucie_pack_size(ucie_pack_size),
    _ucie_pack_timeout(ucie_pack_timeout),
    _ucie_class_buffer_capacity(ucie_class_buffer_capacity),
    _ucie_pack_delay(ucie_pack_delay),
    _class_priority(class_priority),
    _strict_scheduler_enabled(strict_scheduler_enabled),
    _rr_next_pack_class(0),
    _rr_next_tx_class(0),
    _class_buffer(_num_classes),
    _pack_timeout_count(0)
{
  if(_class_priority.empty()) {
    _class_priority.push_back(0);
  }
  _class_priority.resize(_num_classes, _class_priority.back());
}

D2DTxEngine::~D2DTxEngine()
{
  _FreeInternalState();
}

void D2DTxEngine::SetOwnerName(const std::string & owner_name)
{
  _owner_name = owner_name;
}

void D2DTxEngine::_FreeInternalState()
{
  for(int cl = 0; cl < _num_classes; ++cl) {
    while(!_class_buffer[cl].empty()) {
      ClassBufferEntry * entry = _class_buffer[cl].front();
      _class_buffer[cl].pop_front();
      if(entry && entry->packed) {
        delete entry->ucie;
      }
      delete entry;
    }
  }
  while(!_local_credit_queue.empty()) {
    _local_credit_queue.front()->Free();
    _local_credit_queue.pop();
  }
}

int D2DTxEngine::CurrentIngressOccupancy() const
{
  int total = 0;
  for(int cl = 0; cl < _num_classes; ++cl) {
    total += _ClassBufferOccupancy(cl);
  }
  return total;
}

int D2DTxEngine::CurrentPackedUcieOccupancy() const
{
  int total = 0;
  for(int cl = 0; cl < _num_classes; ++cl) {
    for(std::deque<ClassBufferEntry *>::const_iterator it = _class_buffer[cl].begin();
        it != _class_buffer[cl].end(); ++it) {
      if((*it)->packed) {
        ++total;
      }
    }
  }
  return total;
}

long long D2DTxEngine::PackTimeoutCount() const
{
  return _pack_timeout_count;
}

std::vector<int> D2DTxEngine::CurrentClassBufferOccupancyByClass() const
{
  std::vector<int> result(_num_classes, 0);
  for(int cl = 0; cl < _num_classes; ++cl) {
    result[cl] = _ClassBufferOccupancy(cl);
  }
  return result;
}

std::vector<int> D2DTxEngine::CurrentPackAccumulatorOccupancyByClass() const
{
  std::vector<int> result(_num_classes, 0);
  for(int cl = 0; cl < _num_classes; ++cl) {
    for(std::deque<ClassBufferEntry *>::const_iterator it = _class_buffer[cl].begin();
        it != _class_buffer[cl].end(); ++it) {
      const ClassBufferEntry * entry = *it;
      if(entry && !entry->packed) {
        result[cl] += static_cast<int>(entry->flits.size());
      }
    }
  }
  return result;
}

int D2DTxEngine::_ClassBufferOccupancy(int cl) const
{
  assert((cl >= 0) && (cl < _num_classes));
  int occupancy = 0;
  for(std::deque<ClassBufferEntry *>::const_iterator it = _class_buffer[cl].begin();
      it != _class_buffer[cl].end(); ++it) {
    const ClassBufferEntry * entry = *it;
    assert(entry);
    occupancy += entry->packed ?
      entry->ucie->OriginalPayloadSize() :
      static_cast<int>(entry->flits.size());
  }
  return occupancy;
}

void D2DTxEngine::_QueueLocalCredit(int vc)
{
  Credit * credit = Credit::New();
  credit->vc.insert(vc);
  _local_credit_queue.push(credit);
}

void D2DTxEngine::AcceptLocalFlit(Flit * flit)
{
  if(!flit) {
    return;
  }

  int cl = flit->cl;
  if((cl < 0) || (cl >= _num_classes)) {
    ThrowEngineError(_owner_name, "D2D TX received flit with invalid class.");
  }

  if(_ClassBufferOccupancy(cl) >= _ucie_class_buffer_capacity) {
    ThrowEngineError(_owner_name, "D2D class buffer overflow.");
  }

  int vc = flit->vc;
  assert((vc >= 0) && (vc < _num_vcs));

  ClassBufferEntry * packet = 0;
  for(std::deque<ClassBufferEntry *>::reverse_iterator it = _class_buffer[cl].rbegin();
      it != _class_buffer[cl].rend(); ++it) {
    ClassBufferEntry * entry = *it;
    if(!entry->packed && (entry->pid == flit->pid) && !entry->closed) {
      packet = entry;
      break;
    }
  }

  if(!packet) {
    if(!flit->head) {
      ThrowEngineError(_owner_name, "D2D TX received a non-head flit without an open packet entry.");
    }
    packet = new ClassBufferEntry();
    packet->vc = vc;
    packet->pid = flit->pid;
    _class_buffer[cl].push_back(packet);
  }

  if(packet->flits.empty() && (packet->first_enqueue_time < 0)) {
    packet->first_enqueue_time = GetSimTime();
  }

  LogWatchFlitEvent(_owner_name, flit, "ingress");
  UcieTrace::BoundaryArrival(_owner_name, flit);
  UcieTrace::PackAccumulatorEntry(_owner_name, flit);
  packet->flits.push_back(flit);
  if(flit->tail) {
    packet->closed = true;
  }

}

void D2DTxEngine::AdvancePackPipeline()
{
  // Pack delay is represented by ready_time on packed entries inside the
  // single per-class buffer. There is no separate pack-output queue here.
}

bool D2DTxEngine::_IsClassReady(int cl, const std::vector<int> & class_ready) const
{
  assert((cl >= 0) && (cl < _num_classes));
  if(class_ready.empty()) {
    return true;
  }
  if(cl >= static_cast<int>(class_ready.size())) {
    return false;
  }
  return class_ready[cl] != 0;
}

bool D2DTxEngine::_ClassHasReadyUcieFlit(int cl) const
{
  assert((cl >= 0) && (cl < _num_classes));
  if(_class_buffer[cl].empty()) {
    return false;
  }
  const ClassBufferEntry * entry = _class_buffer[cl].front();
  return entry->packed && (entry->ready_time <= GetSimTime());
}

int D2DTxEngine::_SelectReadyTxClass(const std::vector<int> & class_ready) const
{
  if(!_strict_scheduler_enabled) {
    for(int offset = 0; offset < _num_classes; ++offset) {
      int cl = (_rr_next_tx_class + offset) % _num_classes;
      if(_IsClassReady(cl, class_ready) && _ClassHasReadyUcieFlit(cl)) {
        return cl;
      }
    }
    return -1;
  }

  int selected_cl = -1;
  int selected_priority = std::numeric_limits<int>::min();

  for(int offset = 0; offset < _num_classes; ++offset) {
    int cl = (_rr_next_tx_class + offset) % _num_classes;
    if(!_IsClassReady(cl, class_ready) || !_ClassHasReadyUcieFlit(cl)) {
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

bool D2DTxEngine::_TrySchedulePackForClass(int cl)
{
  assert((cl >= 0) && (cl < _num_classes));

  int packed_index = -1;
  int payload_flits = 0;
  int oldest_enqueue_time = -1;
  bool blocked_by_next_packet_size = false;
  bool timeout_fired = false;

  for(size_t i = 0; i < _class_buffer[cl].size(); ++i) {
    ClassBufferEntry * entry = _class_buffer[cl][i];
    assert(entry);
    if(entry->packed) {
      if(packed_index >= 0) {
        break;
      }
      continue;
    }

    if(!entry->closed) {
      break;
    }

    if(packed_index < 0) {
      packed_index = static_cast<int>(i);
      oldest_enqueue_time = entry->first_enqueue_time;
    }

    int packet_size = static_cast<int>(entry->flits.size());
    if(packet_size <= 0) {
      ThrowEngineError(_owner_name, "D2D TX found an empty raw packet entry.");
    }
    if(packet_size > _ucie_flit_payload) {
      ThrowEngineError(_owner_name, "D2D TX raw packet is larger than one UCIe payload.");
    }
    if((payload_flits > 0) && ((payload_flits + packet_size) > _ucie_flit_payload)) {
      blocked_by_next_packet_size = true;
      break;
    }

    payload_flits += packet_size;
    if(payload_flits >= _ucie_flit_payload) {
      break;
    }
  }

  if((packed_index < 0) || (payload_flits <= 0)) {
    return false;
  }

  if(payload_flits < _ucie_pack_size) {
    if(blocked_by_next_packet_size) {
      timeout_fired = false;
    } else if(_ucie_pack_timeout == 0) {
      timeout_fired = true;
    } else if((oldest_enqueue_time >= 0) &&
              ((GetSimTime() - oldest_enqueue_time) >= _ucie_pack_timeout)) {
      timeout_fired = true;
    } else {
      return false;
    }
  }

  UcieFlit * wrapper = new UcieFlit(_local_router_id, _remote_router_id);
  wrapper->id = UcieTrace::NextUnitId();
  wrapper->cl = cl;
  wrapper->pack_start_time = GetSimTime();

  std::vector<int> credit_vcs;
  int consumed_packets = 0;
  int consumed_flits = 0;
  for(size_t i = packed_index;
      (i < _class_buffer[cl].size()) && (consumed_flits < payload_flits); ++i) {
    ClassBufferEntry * entry = _class_buffer[cl][i];
    assert(entry && !entry->packed && entry->closed);
    int packet_size = static_cast<int>(entry->flits.size());
    if((consumed_flits + packet_size) > payload_flits) {
      break;
    }
    if((wrapper->first_enqueue_time < 0) && (entry->first_enqueue_time >= 0)) {
      wrapper->first_enqueue_time = entry->first_enqueue_time;
    }
    while(!entry->flits.empty()) {
      Flit * flit = entry->flits.front();
      entry->flits.pop_front();
      assert(flit->cl == cl);
      credit_vcs.push_back(flit->vc);
      wrapper->AddPayload(flit);
      wrapper->watch = wrapper->watch || flit->watch;
      ++consumed_flits;
    }
    ++consumed_packets;
  }

  if((consumed_packets <= 0) || (wrapper->OriginalPayloadSize() <= 0)) {
    delete wrapper;
    return false;
  }

  if(timeout_fired && (wrapper->OriginalPayloadSize() < _ucie_pack_size)) {
    ++_pack_timeout_count;
  }
  wrapper->padding_flits = std::max(0, _ucie_flit_payload - wrapper->OriginalPayloadSize());
  wrapper->pack_accumulator_entry_time = wrapper->first_enqueue_time;
  wrapper->pack_emit_time = GetSimTime();

  ClassBufferEntry * packed_entry = new ClassBufferEntry();
  packed_entry->packed = true;
  packed_entry->ucie = wrapper;
  packed_entry->credit_vcs = credit_vcs;
  packed_entry->ready_time = GetSimTime() + _ucie_pack_delay;

  std::deque<ClassBufferEntry *>::iterator begin =
    _class_buffer[cl].begin() + packed_index;
  std::deque<ClassBufferEntry *>::iterator end = begin + consumed_packets;
  for(std::deque<ClassBufferEntry *>::iterator it = begin; it != end; ++it) {
    delete *it;
  }
  _class_buffer[cl].erase(begin, end);
  _class_buffer[cl].insert(_class_buffer[cl].begin() + packed_index, packed_entry);

  UcieTrace::PackEmit(_owner_name, wrapper, _ucie_flit_payload);
  UcieTrace::SchedulerEnqueue(_owner_name, wrapper);
  LogWatchUcieEvent(_owner_name, wrapper, "pack_ucie");
  return true;
}

void D2DTxEngine::TrySchedulePack()
{
  for(int offset = 0; offset < _num_classes; ++offset) {
    int cl = (_rr_next_pack_class + offset) % _num_classes;
    if(_TrySchedulePackForClass(cl)) {
      _rr_next_pack_class = (cl + 1) % _num_classes;
    }
  }
}

bool D2DTxEngine::HasSchedulerReadyUcieFlit() const
{
  for(int cl = 0; cl < _num_classes; ++cl) {
    if(_ClassHasReadyUcieFlit(cl)) {
      return true;
    }
  }
  return false;
}

bool D2DTxEngine::HasSchedulerReadyUcieFlit(const std::vector<int> & class_ready) const
{
  for(int cl = 0; cl < _num_classes; ++cl) {
    if(_IsClassReady(cl, class_ready) && _ClassHasReadyUcieFlit(cl)) {
      return true;
    }
  }
  return false;
}

UcieFlit * D2DTxEngine::PopSchedulerReadyUcieFlit()
{
  std::vector<int> all_ready(_num_classes, 1);
  return PopSchedulerReadyUcieFlit(all_ready);
}

UcieFlit * D2DTxEngine::PopSchedulerReadyUcieFlit(const std::vector<int> & class_ready)
{
  int cl = _SelectReadyTxClass(class_ready);
  if(cl < 0) {
    return 0;
  }

  assert(!_class_buffer[cl].empty());
  ClassBufferEntry * entry = _class_buffer[cl].front();
  if(entry->packed && (entry->ready_time <= GetSimTime())) {
    UcieFlit * wrapper = entry->ucie;
    entry->ucie = 0;
    wrapper->scheduler_grant_time = GetSimTime();
    UcieTrace::SchedulerGrant(_owner_name, wrapper);
    for(size_t i = 0; i < entry->credit_vcs.size(); ++i) {
      _QueueLocalCredit(entry->credit_vcs[i]);
    }
    _class_buffer[cl].pop_front();
    delete entry;
    _rr_next_tx_class = (cl + 1) % _num_classes;
    return wrapper;
  }

  return 0;
}

bool D2DTxEngine::HasPendingLocalCredit() const
{
  return !_local_credit_queue.empty();
}

Credit * D2DTxEngine::PopPendingLocalCredit()
{
  if(_local_credit_queue.empty()) {
    return 0;
  }
  Credit * credit = _local_credit_queue.front();
  _local_credit_queue.pop();
  return credit;
}
