// $Id$

/*
 Copyright (c) 2007-2015, Trustees of The Leland Stanford Junior University
 All rights reserved.

 Redistribution and use in source and binary forms, with or without
 modification, are permitted provided that the following conditions are met:

 Redistributions of source code must retain the above copyright notice, this 
 list of conditions and the following disclaimer.
 Redistributions in binary form must reproduce the above copyright notice, this
 list of conditions and the following disclaimer in the documentation and/or
 other materials provided with the distribution.

 THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND
 ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED
 WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE 
 DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT OWNER OR CONTRIBUTORS BE LIABLE FOR
 ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES
 (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES;
 LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON
 ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
 (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS
 SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
*/

#include <iostream>
#include <vector>
#include <cassert>
#include <limits>
#include "random_utils.hpp"
#include "injection.hpp"

using namespace std;

InjectionProcess::InjectionProcess(int nodes, double rate)
  : _nodes(nodes), _rate(rate)
{
  if(nodes <= 0) {
    cout << "Error: Number of nodes must be greater than zero." << endl;
    exit(-1);
  }
  if((rate < 0.0) || (rate > 1.0)) {
    cout << "Error: Injection process must have load between 0.0 and 1.0."
	 << endl;
    exit(-1);
  }
}

void InjectionProcess::reset()
{

}

InjectionProcess * InjectionProcess::New(string const & inject, int nodes, 
					 double load, 
					 Configuration const * const config)
{
  string process_name;
  string param_str;
  size_t left = inject.find_first_of('(');
  if(left == string::npos) {
    process_name = inject;
  } else {
    process_name = inject.substr(0, left);
    size_t right = inject.find_last_of(')');
    if(right == string::npos) {
      param_str = inject.substr(left+1);
    } else {
      param_str = inject.substr(left+1, right-left-1);
    }
  }
  vector<string> params = tokenize_str(param_str);
  if((params.size() <= 1) && (param_str.find(',') != string::npos)) {
    params = tokenize_str("{" + param_str + "}");
  }

  InjectionProcess * result = NULL;
  if(process_name == "bernoulli") {
    result = new BernoulliInjectionProcess(nodes, load);
  } else if(process_name == "single_source") {
    if(params.size() < 1) {
      cout << "Missing source parameter for injection process: " << inject
           << endl;
      exit(-1);
    }
    int single_source = atoi(params[0].c_str());
    result = new SingleSourceInjectionProcess(nodes, load, single_source);
  } else if(process_name == "single_source_on_off") {
    if(params.size() < 4) {
      cout << "Missing parameters for injection process: " << inject
           << ". Expected single_source_on_off(src,alpha,beta,r1[,initial])."
           << endl;
      exit(-1);
    }
    int single_source = atoi(params[0].c_str());
    double alpha = atof(params[1].c_str());
    double beta = atof(params[2].c_str());
    double r1 = atof(params[3].c_str());
    int initial = (params.size() > 4) ? atoi(params[4].c_str()) : 0;
    result = new SingleSourceOnOffInjectionProcess(nodes, load, single_source,
                                                   alpha, beta, r1, initial);
  } else if(process_name == "on_off") {
    bool missing_params = false;
    double alpha = numeric_limits<double>::quiet_NaN();
    if(params.size() < 1) {
      if(config) {
	alpha = config->GetFloat("burst_alpha");
      } else {
	missing_params = true;
      }
    } else {
      alpha = atof(params[0].c_str());
    }
    double beta = numeric_limits<double>::quiet_NaN();
    if(params.size() < 2) {
      if(config) {
	beta = config->GetFloat("burst_beta");
      } else {
	missing_params = true;
      }
    } else {
      beta = atof(params[1].c_str());
    }
    double r1 = numeric_limits<double>::quiet_NaN();
    if(params.size() < 3) {
      r1 = config ? config->GetFloat("burst_r1") : -1.0;
    } else {
      r1 = atof(params[2].c_str());
    }
    if(missing_params) {
      cout << "Missing parameters for injection process: " << inject << endl;
      exit(-1);
    }
    if((alpha < 0.0 && beta < 0.0) || 
       (alpha < 0.0 && r1 < 0.0) || 
       (beta < 0.0 && r1 < 0.0) || 
       (alpha >= 0.0 && beta >= 0.0 && r1 >= 0.0)) {
      cout << "Invalid parameters for injection process: " << inject << endl;
      exit(-1);
    }
    vector<int> initial(nodes);
    if(params.size() > 3) {
      initial = tokenize_int(params[2]);
      initial.resize(nodes, initial.back());
    } else {
      for(int n = 0; n < nodes; ++n) {
	initial[n] = RandomInt(1);
      }
    }
    result = new OnOffInjectionProcess(nodes, load, alpha, beta, r1, initial);
  } else if(process_name == "periodic_burst") {
    if(params.size() < 2) {
      cout << "Missing parameters for injection process: " << inject << endl;
      exit(-1);
    }
    int period = atoi(params[0].c_str());
    int burst_length = atoi(params[1].c_str());
    vector<int> active_sources;
    if(params.size() > 2) {
      active_sources = tokenize_int(params[2]);
    }
    vector<int> phases;
    if(params.size() > 3) {
      phases = tokenize_int(params[3]);
    }
    result = new PeriodicBurstInjectionProcess(nodes, load, period,
                                               burst_length, active_sources,
                                               phases);
  } else {
    cout << "Invalid injection process: " << inject << endl;
    exit(-1);
  }
  return result;
}

//=============================================================

BernoulliInjectionProcess::BernoulliInjectionProcess(int nodes, double rate)
  : InjectionProcess(nodes, rate)
{

}

bool BernoulliInjectionProcess::test(int source)
{
  assert((source >= 0) && (source < _nodes));
  return (RandomFloat() < _rate);
}

//=============================================================

SingleSourceInjectionProcess::SingleSourceInjectionProcess(int nodes,
                                                           double rate,
                                                           int single_source)
  : InjectionProcess(nodes, rate), _single_source(single_source)
{
  if((_single_source < 0) || (_single_source >= _nodes)) {
    cout << "Error: single_source injection process requires a valid source "
         << "within [0, " << (_nodes - 1) << "]." << endl;
    exit(-1);
  }
}

bool SingleSourceInjectionProcess::test(int source)
{
  assert((source >= 0) && (source < _nodes));
  if(source != _single_source) {
    return false;
  }
  return (RandomFloat() < _rate);
}

//=============================================================

OnOffInjectionProcess::OnOffInjectionProcess(int nodes, double rate, 
					     double alpha, double beta, 
					     double r1, vector<int> initial)
  : InjectionProcess(nodes, rate), 
    _alpha(alpha), _beta(beta), _r1(r1), _initial(initial)
{
  assert(alpha <= 1.0);
  assert(beta <= 1.0);
  assert(r1 <= 1.0);
  if(alpha < 0.0) {
    assert(beta >= 0.0);
    assert(r1 >= 0.0);
    _alpha = beta * rate / (r1 - rate);
  } else if(beta < 0.0) {
    assert(alpha >= 0.0);
    assert(r1 >= 0.0);
    _beta = alpha * (r1 - rate) / rate;
  } else {
    assert(r1 < 0.0);
    _r1 = rate * (alpha + beta) / alpha;
  }
  reset();
}

void OnOffInjectionProcess::reset()
{
  _state = _initial;
}

bool OnOffInjectionProcess::test(int source)
{
  assert((source >= 0) && (source < _nodes));

  // advance state
  _state[source] = 
    _state[source] ? (RandomFloat() >= _beta) : (RandomFloat() < _alpha);

  // generate packet
  return _state[source] && (RandomFloat() < _r1);
}

SingleSourceOnOffInjectionProcess::SingleSourceOnOffInjectionProcess(
    int nodes, double rate, int single_source, double alpha, double beta,
    double r1, int initial)
  : InjectionProcess(nodes, rate),
    _single_source(single_source),
    _alpha(alpha),
    _beta(beta),
    _r1(r1),
    _initial(initial ? 1 : 0),
    _state(0)
{
  if((_single_source < 0) || (_single_source >= _nodes)) {
    cout << "Error: single_source_on_off requires a valid source within [0, "
         << (_nodes - 1) << "]." << endl;
    exit(-1);
  }
  if((_alpha < 0.0) || (_alpha > 1.0) ||
     (_beta < 0.0) || (_beta > 1.0) ||
     (_r1 < 0.0) || (_r1 > 1.0)) {
    cout << "Error: single_source_on_off alpha, beta, and r1 must be in [0,1]."
         << endl;
    exit(-1);
  }
  reset();
}

void SingleSourceOnOffInjectionProcess::reset()
{
  _state = _initial;
}

bool SingleSourceOnOffInjectionProcess::test(int source)
{
  assert((source >= 0) && (source < _nodes));
  if(source != _single_source) {
    return false;
  }
  _state = _state ? (RandomFloat() >= _beta) : (RandomFloat() < _alpha);
  return _state && (RandomFloat() < _r1);
}

PeriodicBurstInjectionProcess::PeriodicBurstInjectionProcess(
    int nodes, double rate, int period, int burst_length,
    vector<int> const & active_sources, vector<int> const & phases)
  : InjectionProcess(nodes, rate), _period(period),
    _burst_length(burst_length), _slot(nodes, 0), _active(nodes, 1),
    _phase(nodes, 0)
{
  if(_period <= 0) {
    cout << "Error: periodic_burst requires period > 0." << endl;
    exit(-1);
  }
  if((_burst_length < 0) || (_burst_length > _period)) {
    cout << "Error: periodic_burst requires burst_length within [0, period]."
         << endl;
    exit(-1);
  }

  if(!active_sources.empty()) {
    _active.assign(nodes, 0);
    for(size_t i = 0; i < active_sources.size(); ++i) {
      int const src = active_sources[i];
      if((src < 0) || (src >= nodes)) {
        cout << "Error: periodic_burst active source " << src
             << " is outside [0, " << (nodes - 1) << "]." << endl;
        exit(-1);
      }
      _active[src] = 1;
    }
  }

  if(!phases.empty()) {
    if(phases.size() == 1) {
      int phase = phases[0] % _period;
      if(phase < 0) {
        phase += _period;
      }
      for(int n = 0; n < nodes; ++n) {
        _phase[n] = phase;
      }
    } else if(!active_sources.empty() && (phases.size() == active_sources.size())) {
      for(size_t i = 0; i < active_sources.size(); ++i) {
        int phase = phases[i] % _period;
        if(phase < 0) {
          phase += _period;
        }
        _phase[active_sources[i]] = phase;
      }
    } else if(phases.size() == static_cast<size_t>(nodes)) {
      for(int n = 0; n < nodes; ++n) {
        int phase = phases[n] % _period;
        if(phase < 0) {
          phase += _period;
        }
        _phase[n] = phase;
      }
    } else {
      cout << "Error: periodic_burst phase parameter must be a scalar, match "
           << "the active source count, or contain one entry per node." << endl;
      exit(-1);
    }
  }

  reset();
}

void PeriodicBurstInjectionProcess::reset()
{
  for(int n = 0; n < _nodes; ++n) {
    _slot[n] = 0;
  }
}

bool PeriodicBurstInjectionProcess::test(int source)
{
  assert((source >= 0) && (source < _nodes));

  if(!_active[source]) {
    return false;
  }

  // This process emits a deterministic periodic staircase. A burst of length
  // _burst_length starts every _period slots at the configured phase. The
  // inherited _rate is intentionally ignored so the pattern is controlled
  // entirely by (period, burst_length, phase).
  int phase = (_slot[source] - _phase[source]) % _period;
  if(phase < 0) {
    phase += _period;
  }
  bool const send = (phase < _burst_length);
  ++_slot[source];
  return send;
}
