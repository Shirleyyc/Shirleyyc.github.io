#pragma once

#include <deque>
#include <string>

#include "ucie.hpp"

class UciePhyTxPipeline {
public:
  UciePhyTxPipeline(const std::string & owner_name, int serialization_cycles,
                    int serdes_ratio);
  ~UciePhyTxPipeline();

  void SetOwnerName(const std::string & owner_name);

  bool CanAcceptTxFlit() const;
  void StartSerialization(UcieFlit * flit);
  void Advance();

  bool HasReadyBeat() const;
  const UciePhyBeat * PeekReadyBeat() const;
  UciePhyBeat * PopReadyBeat();

  bool IsSerializing() const;
  int CurrentReadyQueueOccupancy() const;

private:
  struct ActiveSerialization {
    UcieFlit * flit;
    int ready_time;

    ActiveSerialization() : flit(0), ready_time(-1) {}
  };

  std::string _owner_name;
  int _serialization_cycles;
  int _serdes_ratio;
  ActiveSerialization _active;
  std::deque<UciePhyBeat *> _ready_queue;

  void _FreeInternalState();
};
